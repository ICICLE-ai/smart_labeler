"""
ProtoRCD stages as commands: the container arguments shared by Tapis jobs and
self-run scripts, and the scripts themselves.

A self-run script is what a user runs on the cluster instead of letting Smart
Labeler submit a Tapis job: it pulls the stage's container image (cached), checks
the inputs, and runs the container with the inputs bind-mounted at the same
places the Tapis apps use (/images, /output, /coco, /weights, /config). It comes in
two renderings of the same body:

- "batch": submitted with `sbatch`; Slurm writes the log next to where it was submitted.
- "interactive": run with `bash`; from a login node it asks Slurm for a GPU node
  (`srun --pty`) and streams the log to the terminal, also saving it to a file.

Scripts are fetched with a plain curl from the cluster, so they carry no secrets:
the Hugging Face token (needed for SAM3) is read from $HF_TOKEN or the Hugging Face
cache on the cluster.
"""

import os
import posixpath
import re
import shlex
import time

import requests

PROPOSALS_FILE = "proposals.coco.json"

DEFAULT_IMAGES = {
    "detect": os.getenv("PROTORCD_DETECT_IMAGE_URI", "oras://ghcr.io/icicle-ai/protorcd-detect:1.0.0"),
    "embed": os.getenv("PROTORCD_EMBED_IMAGE_URI", "oras://ghcr.io/icicle-ai/protorcd-embed:1.0.0"),
}

STAGE_TITLES = {"detect": "proposal generation (SAM3)", "embed": "embedding generation"}


def embedding_file(model, region):
    """File name jobs/protorcd/embed/run_embed.py writes for one model."""
    return f"{model}_{region}.npz"


# ── Container arguments (shared with the Tapis jobs) ──────────────────────────
def detect_args(body, paths=None):
    """run_detect.py arguments for a ProtoRCDDetectJobRequest, with inputs mounted at
    /images, /output and (when a YAML config is given) /config.

    `paths` runs it without a container instead (Smart Labeler Local): the host
    paths of "images", "output_file" and "config", and --device is passed."""
    if paths is None:
        args = ["--image_dir", "/images", "--output", f"/output/{PROPOSALS_FILE}"]
        if body.get("config_path"):
            args += ["--config", f"/config/{posixpath.basename(body['config_path'])}"]
    else:
        args = ["--image_dir", paths["images"], "--output", paths["output_file"]]
        if body.get("config_path"):
            args += ["--config", paths["config"]]
    for prompt in body["text_prompt"]:
        args += ["--text_prompt", prompt]
    args += [
        "--confidence_threshold", body["confidence_threshold"],
        "--score_threshold", body["score_threshold"],
        "--nms_iou_threshold", body["nms_iou_threshold"],
        "--batch_size", body["batch_size"],
        "--containment_thresh", body["containment_thresh"],
        "--area_ratio_thresh", body["area_ratio_thresh"],
    ]
    if body.get("use_sahi"):
        overlap = body["overlap"]
        args += ["--use_sahi", "--crop_size", body["crop_size"],
                 "--overlap_h", body["overlap_h"] if body.get("overlap_h") is not None else overlap,
                 "--overlap_w", body["overlap_w"] if body.get("overlap_w") is not None else overlap]
    for name in ("min_box_size", "max_box_size"):
        if body.get(name):
            args += [f"--{name}", body[name]]
    for flag in ("return_masks", "compile_model", "overwrite", "keep_partial"):
        if body.get(flag):
            args.append(f"--{flag}")
    # The published container images predate --device; they always use the GPU.
    if paths is not None and body.get("device", "auto") != "auto":
        args += ["--device", body["device"]]
    args += ["--log_level", body.get("log_level", "INFO")]
    return args


def detect_mounts(body):
    """(name, directory on the system, container dir) for each detect input."""
    mounts = [("images", body["imageDir"], "images")]
    if body.get("config_path"):
        mounts.append(("detector config", posixpath.dirname(body["config_path"]), "config"))
    return mounts


def embed_args(body, paths=None):
    """run_embed.py arguments for a ProtoRCDEmbedJobRequest, with inputs mounted at
    /coco, /images, /output and (when weights are given) /weights.

    `paths` runs it without a container instead (Smart Labeler Local): the host
    paths of "coco", "images", "output_dir" and "weights"."""
    device = body.get("device", "cuda")
    if paths is None:
        # Cluster nodes have CUDA or nothing; "auto"/"mps" only mean something locally.
        device = device if device in ("cuda", "cpu") else "cuda"
        paths = {"coco": f"/coco/{posixpath.basename(body['cocoPath'])}", "images": "/images",
                 "output_dir": "/output",
                 "weights": f"/weights/{posixpath.basename(body.get('dinov3_weights') or '')}"}
    args = [
        "--coco", paths["coco"],
        "--image_dir", paths["images"],
        "--output_dir", paths["output_dir"],
        "--models", *body["models"],
        "--region", body["region"],
        "--batch_size", body["batch_size"],
        "--device", device,
        "--dtype", body["dtype"],
        "--dinov3_model_size", body["dinov3_model_size"],
        "--dinov3_image_size", body["dinov3_image_size"],
        "--svd_components", body.get("svd_components", 500),
    ]
    if body.get("dinov3_weights"):
        args += ["--dinov3_weights", paths["weights"]]
    if body.get("overwrite"):
        args.append("--overwrite")
    args += ["--log_level", body.get("log_level", "INFO")]
    return args


def embed_mounts(body):
    mounts = [("images", body["imageDir"], "images"), ("coco", posixpath.dirname(body["cocoPath"]), "coco")]
    if body.get("dinov3_weights"):
        mounts.append(("dinov3 weights", posixpath.dirname(body["dinov3_weights"]), "weights"))
    return mounts


def outputs(stage, body):
    """Files the stage writes, as paths on the system."""
    out = body["outputDir"].rstrip("/")
    if stage == "detect":
        return [f"{out}/{PROPOSALS_FILE}"]
    return [f"{out}/{embedding_file(m, body['region'])}" for m in body["models"]]


# ── Paths on the cluster ──────────────────────────────────────────────────────
def system_root(system, token, tapis_base_url):
    """The Tapis system's root directory, as a bash expression for the cluster.

    Paths picked in Smart Labeler are relative to it: "/" for most systems, or e.g.
    HOST_EVAL($HOME) for systems rooted at the user's home, which becomes ${HOME}.
    Returns "" when it cannot be read, in which case paths are used as they are.
    """
    try:
        resp = requests.get(f"{tapis_base_url}/v3/systems/{system}", params={"select": "rootDir"},
                            headers={"X-Tapis-Token": token}, timeout=20)
        root = (resp.json().get("result") or {}).get("rootDir") or "" if resp.ok else ""
    except (requests.exceptions.RequestException, ValueError):
        return ""
    root = re.sub(r"HOST_EVAL\(\$([A-Za-z_][A-Za-z0-9_]*)\)", r"${\1}", root.strip())
    if root in ("", "/"):
        return ""
    if not re.fullmatch(r"[A-Za-z0-9_./${}-]+", root):
        return ""
    return root.rstrip("/")


# ── Scripts ───────────────────────────────────────────────────────────────────
def _q(value):
    return shlex.quote(str(value))


def _time(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def _image_cache_name(image):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", re.sub(r"^[a-z]+://", "", image)) + ".sif"


def render(stage, body, cluster, *, root="", pipeline_id="", mode="batch", script_id=""):
    """The bash script for one stage. `body` is the stage's validated job request,
    `cluster` the ProtoRCDClusterSettings, `root` from system_root()."""
    assert mode in ("batch", "interactive")
    name = f"protorcd-{stage}"
    image = cluster.get("image") or DEFAULT_IMAGES[stage]
    args = detect_args(body) if stage == "detect" else embed_args(body)
    mounts = detect_mounts(body) if stage == "detect" else embed_mounts(body)
    needs_gpu = stage == "detect" or body.get("device", "cuda") != "cpu"
    gpus = cluster.get("gpus", 1) if needs_gpu else 0

    slurm = [f"--job-name={name}"]
    if cluster.get("account"):
        slurm.append(f"--account={cluster['account']}")
    if cluster.get("partition"):
        slurm.append(f"--partition={cluster['partition']}")
    slurm += [f"--nodes={body['node_count']}", "--ntasks=1", f"--cpus-per-task={body['cores_per_node']}",
              f"--mem={body['memory_mb']}M", f"--time={_time(body['max_minutes'])}"]
    if gpus:
        slurm.append(f"--gpus-per-node={gpus}")
    slurm += cluster.get("extra_options", [])

    path = lambda p: f'"${{ROOT}}"{_q("/" + p.lstrip("/"))}'  # noqa: E731
    lines = ["#!/bin/bash"]
    lines += [
        f"# ProtoRCD {STAGE_TITLES[stage]}, generated by Smart Labeler",
        f"# Pipeline {pipeline_id}, {time.strftime('%Y-%m-%d %H:%M:%S %Z')}" + (f", script {script_id}" if script_id else ""),
        "#",
    ]
    if mode == "batch":
        lines += [
            f"# Submit:  sbatch {name}.sbatch",
            f"# Logs:    {name}-<job id>.log in the directory you submitted from",
            "#          (and a copy under the output directory's logs/ folder)",
        ]
        lines += [f"#SBATCH {opt}" for opt in slurm] + [f"#SBATCH --output={name}-%j.log"]
    else:
        lines += [
            f"# Run:     bash {name}.sh",
            "#          From a login node this asks Slurm for a GPU node and streams the log",
            "#          here; on a node you already hold (salloc, OnDemand) it runs straight away.",
            "#          Add --here to run on the current machine without asking Slurm.",
        ]
    lines += ["", "set -euo pipefail", ""]

    lines += [
        "# ── Settings (edit here if you need to) ─────────────────────────────────────",
        f"MODE={mode}",
        f"STAGE={stage}",
        f"IMAGE={_q(image)}",
        f'SIF_DIR="${{PROTORCD_SIF_DIR:-{cluster.get("sif_dir") or "$HOME/.protorcd/images"}}}"',
        f'ROOT="{root}"   # the Tapis system root the paths below are relative to',
    ]
    for _, directory, target in mounts:
        lines.append(f"{target.upper()}_DIR={path(directory)}")
    lines.append(f"OUTPUT_DIR={path(body['outputDir'])}")
    if stage == "detect" and body.get("config_path"):
        lines.append(f"CONFIG_FILE={path(body['config_path'])}")
    if stage == "embed":
        lines.append(f"COCO_FILE={path(body['cocoPath'])}")
        if body.get("dinov3_weights"):
            lines.append(f"WEIGHTS_FILE={path(body['dinov3_weights'])}")
    # One option per line, with its values.
    groups = []
    for a in args:
        if str(a).startswith("--") or not groups:
            groups.append([a])
        else:
            groups[-1].append(a)
    lines += ["ARGS=("] + ["    " + " ".join(_q(a) for a in g) for g in groups] + [")"]
    srun = ["srun"] + [o for o in slurm if not o.startswith("--job-name")] + [f"--job-name={name}", "--pty"]
    lines.append(f"SRUN=({' '.join(_q(o) for o in srun)})")
    lines.append("")

    lines += [
        "# ── Helpers ─────────────────────────────────────────────────────────────────",
        'say()  { printf "[%s] %s\\n" "$(date +%H:%M:%S)" "$*"; }',
        'die()  { say "ERROR: $*" >&2; exit 1; }',
        "",
    ]
    if mode == "interactive":
        lines += [
            "# ── Get a GPU node (interactive) ────────────────────────────────────────────",
            'HERE=0; [ "${1:-}" = "--here" ] && HERE=1',
            'if [ "$HERE" = 0 ] && [ -z "${SLURM_JOB_ID:-}" ] && command -v srun >/dev/null 2>&1; then',
            '    case "$0" in */bash|bash|-bash|*/sh|sh) die "Save the script to a file and run it with: bash <file>";; esac',
            '    say "Asking Slurm for a node: ${SRUN[*]:1}"',
            '    say "This waits in the queue until a node is free; the log streams here once it starts."',
            '    exec "${SRUN[@]}" bash "$0" --here',
            "fi",
            "",
        ]

    lines += [
        "# ── Log ─────────────────────────────────────────────────────────────────────",
        'mkdir -p "$OUTPUT_DIR/logs"',
        'LOG="$OUTPUT_DIR/logs/$STAGE-$(date +%Y%m%d-%H%M%S)${SLURM_JOB_ID:+-$SLURM_JOB_ID}.log"',
        'exec > >(tee -a "$LOG") 2>&1',
        'say "ProtoRCD $STAGE ($MODE) on $(hostname)${SLURM_JOB_ID:+, Slurm job $SLURM_JOB_ID}"',
        'say "Log: $LOG"',
        "trap 'say \"Stopped with an error at line $LINENO (exit $?). The full log is in $LOG\"' ERR",
        "",
        "# ── Container runtime ───────────────────────────────────────────────────────",
    ]
    if cluster.get("modules"):
        lines += [
            "set +u   # module scripts reference unset variables",
            "# `module` is a shell function login shells set up; a plain `bash script` may not have it.",
            "if ! type module >/dev/null 2>&1; then",
            "    for init in /etc/profile.d/lmod.sh /etc/profile.d/modules.sh /usr/share/lmod/lmod/init/bash \\",
            "                /usr/share/Modules/init/bash; do",
            '        if [ -f "$init" ]; then . "$init"; break; fi',
            "    done",
            "fi",
            'type module >/dev/null 2>&1 || die "The module command is not available here. Load the container runtime yourself, or remove the modules from the settings."',
        ]
        lines += [m for m in cluster["modules"]]
        lines.append("set -u")
    lines += [
        "if command -v apptainer >/dev/null 2>&1; then RUNTIME=apptainer",
        "elif command -v singularity >/dev/null 2>&1; then RUNTIME=singularity",
        'else die "Neither apptainer nor singularity is on PATH. Load it first (e.g. module load apptainer, or singularitypro on Expanse)."',
        "fi",
        'say "Container runtime: $($RUNTIME --version)"',
        "",
        "# ── Container image (pulled once, then reused) ──────────────────────────────",
        'case "$IMAGE" in',
        '    /*.sif) SIF="$IMAGE"; [ -f "$SIF" ] || die "Container image not found: $SIF" ;;',
        "    *)",
        '        mkdir -p "$SIF_DIR"',
        f'        SIF="$SIF_DIR/{_image_cache_name(image)}"',
        '        if [ ! -s "$SIF" ]; then',
        '            say "Pulling $IMAGE into $SIF (first run only)"',
        '            TMP_SIF="$SIF.partial.$$"',
        '            "$RUNTIME" pull "$TMP_SIF" "$IMAGE" || { rm -f "$TMP_SIF"; die "Could not pull $IMAGE. If the package is private, run: $RUNTIME registry login --username <github user> oras://ghcr.io"; }',
        '            mv -f "$TMP_SIF" "$SIF"',
        "        else",
        '            say "Using cached image $SIF"',
        "        fi ;;",
        "esac",
        "",
        "# ── Inputs ──────────────────────────────────────────────────────────────────",
        '[ -d "$IMAGES_DIR" ] || die "Image directory not found: $IMAGES_DIR"',
    ]
    if stage == "detect":
        if body.get("config_path"):
            lines.append('[ -f "$CONFIG_FILE" ] || die "Detector config not found: $CONFIG_FILE"')
        lines += [
            "# SAM3's checkpoint is gated on Hugging Face: use $HF_TOKEN, or the token `hf auth login` saved.",
            'HF_TOKEN_FILE="${HF_HOME:-$HOME/.cache/huggingface}/token"',
            'if [ -z "${HF_TOKEN:-}" ] && [ -s "$HF_TOKEN_FILE" ]; then HF_TOKEN="$(cat "$HF_TOKEN_FILE")"; fi',
            'if [ -n "${HF_TOKEN:-}" ]; then',
            '    export HF_TOKEN APPTAINERENV_HF_TOKEN="$HF_TOKEN" SINGULARITYENV_HF_TOKEN="$HF_TOKEN"',
            '    say "Hugging Face token: set"',
            "else",
            '    say "WARNING: no Hugging Face token (export HF_TOKEN=... first). Fine only if the SAM3 checkpoint is already cached."',
            "fi",
        ]
    else:
        lines.append('[ -f "$COCO_FILE" ] || die "Proposals file not found: $COCO_FILE (has the proposal job finished?)"')
        if body.get("dinov3_weights"):
            lines.append('[ -f "$WEIGHTS_FILE" ] || die "DINOv3 weights not found: $WEIGHTS_FILE"')
    lines.append('mkdir -p "$OUTPUT_DIR"')

    binds = []
    for _, _, target in mounts:
        binds.append(f'"${target.upper()}_DIR:/{target}:ro"')
    binds.append('"$OUTPUT_DIR:/output"')
    lines += [
        f"BINDS=({' '.join(binds)})",
        'BIND_ARGS=(); for b in "${BINDS[@]}"; do BIND_ARGS+=(--bind "$b"); done',
    ]
    if gpus:
        lines += [
            "if command -v nvidia-smi >/dev/null 2>&1; then",
            '    say "GPU: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | paste -sd ";" -)"',
            "else",
            '    say "WARNING: nvidia-smi not found; this node may have no GPU."',
            "fi",
        ]
    lines += [
        "",
        "# ── Run ─────────────────────────────────────────────────────────────────────",
        'say "Inputs:  $IMAGES_DIR"',
        'say "Output:  $OUTPUT_DIR"',
        'say "Command: $RUNTIME run --nv ${BIND_ARGS[*]} $SIF ${ARGS[*]}"',
        "SECONDS=0",
        '"$RUNTIME" run --nv "${BIND_ARGS[@]}" "$SIF" "${ARGS[@]}"',
        'say "Finished in $((SECONDS / 60)) min $((SECONDS % 60)) s. Wrote:"',
    ]
    for f in outputs(stage, body):
        lines.append(f'say "  $OUTPUT_DIR/{posixpath.basename(f)}"')
    lines += [
        'say "Back in Smart Labeler, point the pipeline at these files to continue."',
        "",
    ]
    return "\n".join(lines)
