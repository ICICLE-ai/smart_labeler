"""The job command lines (unchanged for Tapis) and parsing Slurm's answers."""

import protorcd_scripts as ps
from local.jobs import store
from local.jobs.ssh_slurm import parse_sbatch, parse_srun_job_id, slurm_status
from schemas import ProtoRCDDetectJobRequest, ProtoRCDEmbedJobRequest


def _detect(**kw):
    return ProtoRCDDetectJobRequest(system="s", imageDir="/d/imgs", outputDir="/d/out", **kw).model_dump()


def _embed(**kw):
    return ProtoRCDEmbedJobRequest(system="s", imageDir="/d/imgs", cocoPath="/d/out/proposals.coco.json",
                                   outputDir="/d/emb", **kw).model_dump()


def test_container_args_are_unchanged():
    # The published container images are called exactly as before local mode existed.
    assert ps.detect_args(_detect(device="mps")) == [
        "--image_dir", "/images", "--output", "/output/proposals.coco.json",
        "--text_prompt", "visual", "--confidence_threshold", 0.2, "--score_threshold", 0.4,
        "--nms_iou_threshold", 0.4, "--batch_size", 4, "--containment_thresh", 0.85,
        "--area_ratio_thresh", 0.6, "--log_level", "INFO"]
    args = ps.embed_args(_embed(device="auto", dinov3_weights="/w/d.pth"))
    assert args[:6] == ["--coco", "/coco/proposals.coco.json", "--image_dir", "/images", "--output_dir", "/output"]
    assert args[args.index("--device") + 1] == "cuda"
    assert args[args.index("--dinov3_weights") + 1] == "/weights/d.pth"


def test_local_args_use_host_paths_and_device():
    args = ps.detect_args(_detect(device="mps", config_path="/c/x.yaml"),
                          {"images": "/real/imgs", "output_file": "/real/out/p.json", "config": "/real/c/x.yaml"})
    assert args[:4] == ["--image_dir", "/real/imgs", "--output", "/real/out/p.json"]
    assert args[args.index("--config") + 1] == "/real/c/x.yaml"
    assert args[args.index("--device") + 1] == "mps"
    assert "--device" not in ps.detect_args(_detect(), {"images": "i", "output_file": "o"})
    args = ps.embed_args(_embed(device="auto"), {"coco": "/r/c.json", "images": "/r/i", "output_dir": "/r/o"})
    assert args[args.index("--device") + 1] == "auto"


def test_render_uses_absolute_paths_without_a_tapis_root():
    script = ps.render("detect", _detect(), {"account": "abc", "gpus": 1}, root="", mode="batch")
    assert 'ROOT=""' in script and "#SBATCH --account=abc" in script


def test_sbatch_and_srun_parsing():
    assert parse_sbatch("12345\n") == "12345"
    assert parse_sbatch("12345;cluster") == "12345"
    assert parse_sbatch("sbatch: error: invalid account") is None
    assert parse_srun_job_id("srun: job 778 queued and waiting for resources") == "778"
    assert parse_srun_job_id("[10:00:01] ProtoRCD detect (interactive) on c1, Slurm job 991") == "991"
    assert parse_srun_job_id("nothing yet") is None


def test_slurm_states():
    assert slurm_status("PENDING") == store.QUEUED
    assert slurm_status("RUNNING") == store.RUNNING
    assert slurm_status("COMPLETED") == store.FINISHED
    assert slurm_status("CANCELLED by 1234") == store.CANCELLED
    assert slurm_status("OUT_OF_MEMORY") == store.FAILED
    assert slurm_status("TIMEOUT") == store.FAILED
