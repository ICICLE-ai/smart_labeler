import re

from pydantic import BaseModel, Field, ConfigDict, field_validator
from typing import Optional, List, Any


# ── Shared path models ────────────────────────────────────────────────────────

class PipePath(BaseModel):
    pipe_id: int

class ConfigPath(BaseModel):
    config_id: int

class DigidSystemPath(BaseModel):
    digid: str
    system: str

class DigidPath(BaseModel):
    digid: str

class PipeIdSystemPath(BaseModel):
    pipeid: str
    system: str

class PipeIdIdPath(BaseModel):
    pipeid: str
    id: int

class PipeIdOdIdPath(BaseModel):
    pipeid: str
    od_id: str

class IdPath(BaseModel):
    id: str

class IdsPath(BaseModel):
    ids: str

class PipeIdPath(BaseModel):
    pipeId: int

class PipeIdConfigIdPath(BaseModel):
    pipeId: int
    configId: int

class JobIdPath(BaseModel):
    job_id: str

class PipeJobPath(BaseModel):
    pipeId: int
    jobId: str

class SystemPath(BaseModel):
    system: str

class McIdPath(BaseModel):
    mc_id: str

class SecretNamePath(BaseModel):
    secret_name: str


# ── Pipelines ─────────────────────────────────────────────────────────────────

class PipelineCreate(BaseModel):
    name: str
    description: str = ""
    slurmaccount: str = ""
    reservation: str = Field("", pattern=r"^[A-Za-z0-9_.\-]*$", description="Slurm reservation (--reservation); empty for none")
    type: str = "DETECTION"

    model_config = ConfigDict(extra="ignore")


class PipelineUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    slurmaccount: Optional[str] = None
    reservation: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_.\-]*$", description="Slurm reservation (--reservation); empty for none")
    type: Optional[str] = None

    model_config = ConfigDict(extra="ignore")


class PipelineOut(BaseModel):
    pid: int
    name: str
    description: str
    slurmaccount: str
    reservation: str
    is_demo: bool
    type: str


class IdOut(BaseModel):
    id: int


class MessageOut(BaseModel):
    message: str


# ── Annotator Configuration ───────────────────────────────────────────────────

class AnnotatorConfigCreate(BaseModel):
    system: str
    srcImgDir: str
    annotationFilePath: str
    fileType: str = "default"
    # Where the annotation file itself lives. Blank means "same as system".
    annotationSystem: str = ""

    model_config = ConfigDict(extra="ignore")


class AnnotatorConfigUpdate(BaseModel):
    system: Optional[str] = None
    srcImgDir: Optional[str] = None
    annotationFilePath: Optional[str] = None
    fileType: Optional[str] = None
    annotationSystem: Optional[str] = None

    model_config = ConfigDict(extra="ignore")


class AnnotatorConfigOut(BaseModel):
    id: int
    system: str
    srcImgDir: str
    annotationFilePath: str
    fileType: str
    annotationSystem: str
    parentPipelineId: int


# ── Files ─────────────────────────────────────────────────────────────────────

class ImgQuery(BaseModel):
    imgURL: Optional[str] = None
    filePath: Optional[str] = None


class DirQuery(BaseModel):
    dir: str


class DirContentsQuery(BaseModel):
    dir: str = ""


class ImgsInDirQuery(BaseModel):
    dir: str
    n: int = 50000


class SaveFileQuery(BaseModel):
    path: str


class BatchImgRequest(BaseModel):
    files: List[str]


class BatchImgItem(BaseModel):
    path: str
    data: Optional[str] = None
    mime: Optional[str] = None
    error: Optional[str] = None


class BatchImgResponse(BaseModel):
    images: List[BatchImgItem]


class FileListOut(BaseModel):
    files: List[str]


class ImgListOut(BaseModel):
    img: List[str]
    num: int


class ImgsOut(BaseModel):
    imgs: List[str]


class DirItem(BaseModel):
    name: str
    path: str


class DirContentsOut(BaseModel):
    dirs: List[DirItem]
    imgs: List[str]


# ── Object Detection Pipeline ─────────────────────────────────────────────────

class QueryImageConfigOut(BaseModel):
    id: int
    objectnessThreshold: float
    nmsIoUThreshold: float
    similarityThreshold: float
    queryImagePath: str
    outputDir: str
    device: str
    method: str
    system: str
    name: str = ""
    classification_name: str = ""
    proposer_ids: str = ""
    embedder_ids: str = ""
    proposer_models: str = ""
    embedder_models: str = ""
    is_sahi: bool = False
    is_query_dir: bool = False
    tile_size: int = 960
    overlap_ratio: float = 0.2
    batch_size: int = 4
    node_count: int = 1
    cores_per_node: int = 8
    memory_mb: int = 64800
    max_minutes: int = 210
    object_feature_tensor_file_path: str = ""
    class_support_paths: str = ""
    proposal_tensor_paths: str = ""
    objectnessThresholdJobId: Optional[str] = None
    detectionJobId: Optional[str] = None


class ObjectDetectionPipelineOut(BaseModel):
    id: int
    system: Optional[str] = None
    srcImgDir: Optional[str] = None
    annotationFilePath: Optional[str] = None
    model_ids: Optional[str] = None
    method: Optional[str] = None
    device: Optional[str] = None
    outputDir: Optional[str] = None
    cropSize: Optional[int] = None
    generateClassSupportJobId: Optional[str] = None
    classSupportsPath: Optional[str] = None
    current_query_image_configuration: Optional[int] = None
    name: Optional[str] = None
    crop_sizes: Optional[str] = None
    model_names: Optional[str] = None
    is_demo: bool = False
    query_image_configuration: Optional[Any] = None


class ClassSupportsQuery(BaseModel):
    optimize_crop_size: bool = False


class ClassSupportsRequest(BaseModel):
    srcImgDir: str
    annotationFilePath: str
    system: str
    method: str
    cropSize: Any = 1024
    device: str
    outputDir: str
    model_ids: str = ""
    name: str = ""
    crop_sizes: str = "1024"
    newPatra: bool = False

    model_config = ConfigDict(extra="ignore")


class ObjectDetectionRequest(BaseModel):
    queryImagePath: str
    system: str
    method: str
    device: str
    outputDir: str
    objectnessThreshold: float
    similarityThreshold: float
    nmsIoUThreshold: float
    name: str = ""
    embedder_ids: str = "4"
    proposer_ids: str = "1"
    is_sahi: bool = False
    is_query_dir: bool = False
    tile_size: int = 960
    overlap_ratio: float = 0.2
    batch_size: int = 4
    node_count: int = 1
    cores_per_node: int = 8
    memory_mb: int = 64800
    max_minutes: int = 210
    newPatra: bool = False

    model_config = ConfigDict(extra="ignore")


class ObjectClassificationRequest(BaseModel):
    id: int
    queryImagePath: str
    system: str
    outputDir: str
    objectnessThreshold: float
    similarityThreshold: float
    class_support_paths: str
    proposal_tensor_paths: str
    is_query_dir: bool = False
    name: str = ""

    model_config = ConfigDict(extra="ignore")


class ClassSupportTensorUpdate(BaseModel):
    class_support_tensor_file_path: str
    crop_size: int


class QueryImageConfigUpdate(BaseModel):
    objectnessThreshold: Optional[float] = None
    nmsIoUThreshold: Optional[float] = None
    similarityThreshold: Optional[float] = None
    queryImagePath: Optional[str] = None
    outputDir: Optional[str] = None
    device: Optional[str] = None
    method: Optional[str] = None
    system: Optional[str] = None
    name: Optional[str] = None
    proposer_ids: Optional[str] = None
    embedder_ids: Optional[str] = None
    proposer_models: Optional[str] = None
    embedder_models: Optional[str] = None
    is_sahi: Optional[bool] = None
    is_query_dir: Optional[bool] = None
    tile_size: Optional[int] = None
    overlap_ratio: Optional[float] = None
    batch_size: Optional[int] = None
    node_count: Optional[int] = None
    cores_per_node: Optional[int] = None
    memory_mb: Optional[int] = None
    max_minutes: Optional[int] = None
    class_support_paths: Optional[str] = None
    proposal_tensor_paths: Optional[str] = None

    model_config = ConfigDict(extra="ignore")


class ObjectDetectionUpdate(BaseModel):
    srcImgDir: Optional[str] = None
    annotationFilePath: Optional[str] = None
    cropSize: Optional[int] = None
    device: Optional[str] = None
    method: Optional[str] = None
    system: Optional[str] = None
    outputDir: Optional[str] = None
    class_supports_tensor_file_path: Optional[str] = None
    generate_class_supports_job_id: Optional[str] = None
    current_query_image_configuration: Optional[int] = None
    name: Optional[str] = None
    crop_sizes: Optional[str] = None

    model_config = ConfigDict(extra="ignore")


# ── Jobs ──────────────────────────────────────────────────────────────────────

class JobStatusOut(BaseModel):
    job_id: Optional[str] = None
    status: Optional[str] = None
    condition: Optional[str] = None
    message: Optional[str] = None
    execSystemOutputDir: Optional[str] = None
    execSystemId: Optional[str] = None


# ── Admin ─────────────────────────────────────────────────────────────────────

class IsAdminOut(BaseModel):
    is_admin: bool


# ── Vault ─────────────────────────────────────────────────────────────────────

class VaultSecretWrite(BaseModel):
    data: dict


class VaultSecretRead(BaseModel):
    secret: Optional[str] = None


# ── ProtoRCD ──────────────────────────────────────────────────────────────────

class _HPCResources(BaseModel):
    node_count: int = Field(1, ge=1)
    cores_per_node: int = Field(8, ge=1)
    memory_mb: int = Field(64800, ge=1024)
    max_minutes: int = Field(210, ge=1)


class ProtoRCDExecution(BaseModel):
    """How a Smart Labeler Local job runs on an SSH profile (ignored for Tapis and local runs)."""
    mode: str = Field("batch", pattern=r"^(batch|interactive)$",
                      description="batch: sbatch; interactive: srun --pty in a session kept open by the app")
    # Filled in from the SSH profile's cluster settings when not given.
    cluster: Optional[dict] = None

    model_config = ConfigDict(extra="ignore")


class _RunTarget(BaseModel):
    """Where a job runs. Empty for the hosted Tapis deployment; in Smart Labeler Local,
    "local" (this computer) or an SSH profile's system id (ssh-...)."""
    run_on: str = Field("", pattern=r"^(|local|ssh-[a-z0-9]{4,32})$")
    execution: ProtoRCDExecution = Field(default_factory=ProtoRCDExecution)


_LOG_LEVEL = r"^(DEBUG|INFO|WARNING|ERROR)$"


class ProtoRCDDetectJobRequest(_HPCResources, _RunTarget):
    """Every option of jobs/protorcd/detect/run_detect.py (paths are on `system`)."""
    name: str = "ProtoRCD proposals"
    system: str
    imageDir: str = Field(description="Image directory on `system` (searched recursively)")
    outputDir: str = Field(description="Archive directory; receives proposals.coco.json")
    # One or more SAM3 prompts. Older records hold a single string.
    text_prompt: List[str] = Field(default_factory=lambda: ["visual"], min_length=1)
    confidence_threshold: float = Field(0.2, ge=0, le=1)
    score_threshold: float = Field(0.4, ge=0, le=1)
    nms_iou_threshold: float = Field(0.4, ge=0, le=1)
    batch_size: int = Field(4, ge=1, le=256)
    use_sahi: bool = False
    crop_size: int = Field(1008, ge=64)
    overlap: float = Field(0.25, ge=0, lt=1, description="Tile overlap, used for whichever of overlap_h/overlap_w is unset")
    overlap_h: Optional[float] = Field(None, ge=0, lt=1)
    overlap_w: Optional[float] = Field(None, ge=0, lt=1)
    min_box_size: Optional[int] = Field(None, ge=1, description="Drop boxes narrower or shorter than this (px)")
    max_box_size: Optional[int] = Field(None, ge=1, description="Drop boxes wider or taller than this (px)")
    containment_thresh: float = Field(0.85, ge=0, le=1, description="SAHI merge: drop a box mostly inside another")
    area_ratio_thresh: float = Field(0.6, ge=0, le=1, description="SAHI merge: ...when it is at most this fraction of the other's area")
    return_masks: bool = False
    compile_model: bool = False
    # Only local runs pass it; the published container images pick the GPU themselves.
    device: str = Field("auto", pattern=r"^(auto|cuda|mps|cpu)$")
    config_path: str = Field("", description="Optional ProtoRCD SAM3 YAML config on `system`; the options above override it")
    overwrite: bool = Field(False, description="Ignore an existing checkpoint and start over")
    keep_partial: bool = Field(False, description="Keep the checkpoint file after the COCO file is written")
    log_level: str = Field("INFO", pattern=_LOG_LEVEL)

    model_config = ConfigDict(extra="ignore")

    @field_validator("text_prompt", mode="before")
    @classmethod
    def _prompts(cls, v):
        items = [v] if isinstance(v, str) else list(v or [])
        return [p.strip() for p in items if isinstance(p, str) and p.strip()]


class ProtoRCDEmbedJobRequest(_HPCResources, _RunTarget):
    """Every option of jobs/protorcd/embed/run_embed.py (paths are on `system`)."""
    name: str = "ProtoRCD embeddings"
    system: str
    imageDir: str
    cocoPath: str = Field(description="proposals.coco.json written by the detect job")
    outputDir: str = Field(description="Archive directory; receives <model>_<region>.npz")
    models: List[str] = Field(default_factory=lambda: ["dinov3", "bioclip"])
    region: str = Field("box", pattern=r"^(box|mask)$")
    batch_size: int = Field(16, ge=1, le=512)
    # auto and mps are for Smart Labeler Local; on a cluster they mean cuda.
    device: str = Field("cuda", pattern=r"^(auto|cuda|mps|cpu)$")
    dtype: str = Field("float32", pattern=r"^(float32|float16)$")
    dinov3_model_size: str = Field("hugeplus", pattern=r"^(small|base|large|hugeplus)$")
    dinov3_image_size: int = Field(1024, ge=64)
    dinov3_weights: str = Field("", description="DINOv3 checkpoint path on `system` (optional)")
    svd_components: int = Field(500, ge=1, description="Positional-debiasing SVD rank (DINOv3 debiased only)")
    overwrite: bool = Field(False, description="Recompute even if the output file already exists")
    log_level: str = Field("INFO", pattern=_LOG_LEVEL)

    model_config = ConfigDict(extra="ignore")


class ProtoRCDClusterSettings(BaseModel):
    """Slurm and Apptainer settings for running a stage with a script instead of Tapis."""
    account: str = Field("", pattern=r"^[A-Za-z0-9_.\-]*$", description="Slurm account (-A)")
    partition: str = Field("", pattern=r"^[A-Za-z0-9_.,\-]*$", description="Slurm partition; empty for the cluster default")
    gpus: int = Field(1, ge=0, le=16, description="GPUs per node")
    # Each extra option is one Slurm flag, e.g. --qos=normal or --constraint=a100.
    extra_options: List[str] = Field(default_factory=list)
    # Run before anything else, e.g. `module load singularitypro`.
    modules: List[str] = Field(default_factory=list)
    image: str = Field("", description="Container: oras://, docker://, library:// or https:// URI, or a .sif path "
                                       "on the cluster; empty for the default image")
    sif_dir: str = Field("$HOME/.protorcd/images", pattern=r"^[A-Za-z0-9_./~${}\-]+$",
                         description="Where pulled images are cached on the cluster")

    model_config = ConfigDict(extra="ignore")

    @field_validator("extra_options", mode="before")
    @classmethod
    def _flags(cls, v):
        items = [x.strip() for x in (v or []) if isinstance(x, str) and x.strip()]
        for x in items:
            if not re.fullmatch(r"--?[A-Za-z][\w-]*(=[\w.,:/+@%=-]+)?", x):
                raise ValueError(f"Not a Slurm option: {x!r} (expected e.g. --qos=normal)")
        return items

    @field_validator("modules", mode="before")
    @classmethod
    def _modules(cls, v):
        items = [x.strip() for x in (v or []) if isinstance(x, str) and x.strip()]
        for x in items:
            if not re.fullmatch(r"module (load|unload|use|purge|swap|reset)( [\w./+:@-]+)*", x):
                raise ValueError(f"Only `module ...` commands are allowed here: {x!r}")
        return items

    @field_validator("image")
    @classmethod
    def _image(cls, v):
        v = v.strip()
        if v and not re.fullmatch(r"((oras|docker|library|https?)://[\w./:@+-]+|/[\w./+-]+\.sif)", v):
            raise ValueError("Expected an oras://, docker://, library:// or https:// URI, or an absolute .sif path")
        return v


class ProtoRCDScriptPath(BaseModel):
    script_id: str = Field(pattern=r"^[A-Za-z0-9_-]{16,64}$")
    name: str


class ProtoRCDScriptRequest(BaseModel):
    """A stage's job configuration plus the cluster settings, rendered as scripts."""
    stage: str = Field(pattern=r"^(detect|embed)$")
    config: dict
    cluster: ProtoRCDClusterSettings = Field(default_factory=ProtoRCDClusterSettings)

    model_config = ConfigDict(extra="ignore")


class ProtoRCDTriageSessionRequest(BaseModel):
    labels: List[str] = Field(min_length=1, description="Class names; ids 1..n in this order (0 = background)")
    seed: int = Field(0, ge=0)
    batch_size: int = Field(50, ge=1, le=1000)
    calibration_size: int = Field(100, ge=2, le=5000)
    max_rounds: int = Field(10, ge=1, le=1000)

    model_config = ConfigDict(extra="ignore")


class ProtoRCDTriageFilesRequest(BaseModel):
    """Proposals and embeddings made outside this pipeline's jobs, all on one HPC system."""
    system: str
    imageDir: str = Field(description="Image directory the proposals' file names are relative to")
    cocoPath: str = Field(description="Stage-1 proposals COCO file")
    dinov3Path: str = Field(pattern=r"\.npz$", description="DINOv3 (or debiased DINOv3) embeddings of cocoPath")
    bioclipPath: str = Field(pattern=r"\.npz$", description="BioCLIP embeddings of cocoPath")
    outputDir: str = Field("", description="Where exports are saved; defaults to bioclipPath's directory")

    model_config = ConfigDict(extra="ignore")


class ProtoRCDReviewRequest(BaseModel):
    """What goes into the annotator's starting file (see protorcd.review_coco)."""
    flagAuto: bool = Field(True, description="Flag auto-decided boxes nobody checked, so the reviewer can confirm them")
    includeUndecided: bool = Field(True, description="Add proposals the triage did not decide, as 'unknown' flagged for review")
    includeBackground: bool = Field(False, description="Keep boxes labelled background")
    rebuild: bool = Field(False, description="Write a fresh file from the triage results instead of reopening the last one")
    model_config = ConfigDict(extra="ignore")


class ProtoRCDExportQuery(BaseModel):
    include_background: bool = False
    save: bool = Field(False, description="Also write the export next to the embeddings on the HPC system")
