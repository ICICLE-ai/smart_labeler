"""
`smart-labeler setup-jobs` and `smart-labeler download-models`: the one-time steps
that need the internet, run by the user in a terminal.

setup-jobs builds one Python environment per stage (detect: SAM3; embed: DINOv3 and
BioCLIP), mirroring the container recipes detect.def and embed.def, because their
pinned dependencies conflict (sam3 pins numpy 1.26). PyTorch comes from the index
that suits the machine: CUDA builds when an NVIDIA GPU is present, the macOS build
(with Apple MPS) on a Mac, otherwise CPU.

download-models fetches the model weights into the Hugging Face cache and then turns
offline mode on, after which jobs never touch the network.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import local.netguard as netguard
import local.secret_store as secret_store
import local.settings as settings
from local import paths

TORCH = ("torch==2.9.1", "torchvision==0.24.1")
TORCH_INDEX = {
    "cu126": "https://download.pytorch.org/whl/cu126",
    "cu128": "https://download.pytorch.org/whl/cu128",
    "cpu": "https://download.pytorch.org/whl/cpu",
}
DINOV3_GIT = "https://github.com/facebookresearch/dinov3.git"


class SetupError(Exception):
    pass


def _run(cmd, log, env=None, cwd=None):
    log("$ " + " ".join(str(c) for c in cmd))
    proc = subprocess.run([str(c) for c in cmd], env=env, cwd=cwd)
    if proc.returncode != 0:
        raise SetupError(f"Command failed (exit {proc.returncode}): {' '.join(str(c) for c in cmd)}")


def env_python(env_dir):
    env_dir = Path(env_dir)
    return env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def detect_accelerator():
    """'cu126' / 'cu128' with an NVIDIA GPU, 'mac' on macOS, else 'cpu'."""
    if sys.platform == "darwin":
        return "mac"
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            out = subprocess.run([smi, "--query-gpu=compute_cap", "--format=csv,noheader"],
                                 capture_output=True, text=True, timeout=30).stdout
            caps = [float(c) for c in out.split() if c.replace(".", "").isdigit()]
            # Blackwell (sm_100/120) needs the CUDA 12.8 wheels; older GPUs (down to
            # Volta sm_70) work with 12.6.
            return "cu128" if caps and max(caps) >= 10 else "cu126"
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return "cu126"
    return "cpu"


def _sitecustomize(py, log):
    """Install the offline-mode network guard into the environment."""
    purelib = subprocess.run([str(py), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                             capture_output=True, text=True, check=True).stdout.strip()
    target = Path(purelib) / "sitecustomize.py"
    target.write_text(netguard.sitecustomize_source(), encoding="utf-8")
    log(f"Installed the offline network guard: {target}")


def setup(stages=("detect", "embed"), accelerator="auto", envs_dir=None, log=print):
    if sys.version_info < (3, 10):
        raise SetupError("Python 3.10 or newer is needed to build the job environments.")
    if not shutil.which("git"):
        raise SetupError("git is needed (SAM3 and DINOv3 are installed from GitHub). Install git and retry.")
    accelerator = detect_accelerator() if accelerator == "auto" else accelerator
    envs_dir = Path(envs_dir or settings.data_dir() / "envs")
    envs_dir.mkdir(parents=True, exist_ok=True)
    log(f"Building job environments in {envs_dir} for {accelerator}")
    pip_env = {**os.environ, "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PYTHONNOUSERSITE": "1"}

    for stage in stages:
        env_dir = envs_dir / f"{stage}-env"
        py = env_python(env_dir)
        if not py.exists():
            _run([sys.executable, "-m", "venv", env_dir], log)
        _run([py, "-m", "pip", "install", "--upgrade", "pip"], log, pip_env)
        torch_cmd = [py, "-m", "pip", "install", *TORCH]
        if accelerator in TORCH_INDEX:
            torch_cmd += ["--index-url", TORCH_INDEX[accelerator]]
        _run(torch_cmd, log, pip_env)
        reqs = paths.jobs_root() / stage / "requirements-local.txt"
        _run([py, "-m", "pip", "install", "-r", reqs], log, pip_env)

        changes = {f"{stage}_python": str(py)}
        if stage == "embed":
            repo = envs_dir / "dinov3"
            if not (repo / "hubconf.py").exists():
                _run(["git", "clone", "--depth", "1", DINOV3_GIT, repo], log)
            if (repo / "requirements.txt").exists():
                _run([py, "-m", "pip", "install", "-r", repo / "requirements.txt"], log, pip_env)
            changes["dinov3_repo"] = str(repo)
            check = "import torch, torchvision, open_clip, bioclip, pycocotools"
        else:
            check = "from sam3.model_builder import build_sam3_image_model"
        _run([py, "-m", "pip", "check"], log, pip_env)
        _run([py, "-c", check], log, pip_env)
        _sitecustomize(py, log)
        settings.update(changes)
        log(f"{stage}: ready ({py})")
    return settings.load()


_DOWNLOAD = {
    # Building the model fetches SAM3's (gated) checkpoint into the Hugging Face cache.
    "detect": "from sam3.model_builder import build_sam3_image_model\n"
              "build_sam3_image_model(device='cpu', eval_mode=True)\n"
              "print('SAM3 checkpoint cached')",
    # pybioclip downloads BioCLIP's weights on first use.
    "embed": "from bioclip.predict import BaseClassifier\n"
             "BaseClassifier(device='cpu')\n"
             "print('BioCLIP weights cached')",
}


def download_models(stages=("detect", "embed"), log=print):
    env = {**os.environ, "PYTHONNOUSERSITE": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}
    env.pop("SMART_LABELER_OFFLINE", None)
    token = secret_store.hf_token()
    if token:
        env["HF_TOKEN"] = token
    elif "detect" in stages:
        log("No Hugging Face token is saved. SAM3 is gated: request access at "
            "https://huggingface.co/facebook/sam3, then save your token in Smart Labeler "
            "(Settings → Hugging Face token) or export HF_TOKEN, and retry.")
    for stage in stages:
        py = settings.get(f"{stage}_python")
        if not py:
            raise SetupError(f"The {stage} environment is not set up; run `smart-labeler setup-jobs` first.")
        _run([py, "-c", _DOWNLOAD[stage]], log, env)
    if "embed" in stages and not settings.get("dinov3_weights"):
        log("DINOv3's weights are distributed by Meta on request (https://ai.meta.com/dinov3/). "
            "Download the checkpoint and set its path under Settings → DINOv3 weights.")
    settings.update({"offline": True})
    log("Offline mode is on: jobs will not use the network from now on (Settings to change).")
