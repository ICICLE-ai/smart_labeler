# ProtoRCD jobs — proposals and embeddings for triage

The [ProtoRCD](https://github.com/OSU-SAI-Lab/ProtoRCD/tree/main/protorcd_pipeline)
pipeline. Stages 1 and 2 run either as a Tapis job or from an Apptainer image on a user's
own node; stage 3 is a WebSocket service for NRP. The two stages are independent: each reads files and writes files, and
the only link between them is the COCO **annotation id**.

```
images ─► detect ─► proposals.coco.json ─► embed ─► dinov3_box.npz + bioclip_box.npz ─► triage server (NRP)
```

The model code is copied unchanged from ProtoRCD commit `accd349` (each file says so in
its first line; license in [LICENSE](LICENSE)). Only the runners and the file formats are
ours:

Each folder has its own README with the files, every option, and how to build and run it.

| Folder | From ProtoRCD (unchanged) | Ours |
|---|---|---|
| [detect/](detect/) | `detector.py`, `sahi_utils.py`, `utils.py` (`detect/sam3_text/`) | `run_detect.py`, `export_coco.py`, `detect.def` |
| [embed/](embed/) | `dinov3.py`, `bioclip.py`, `crops.py`, `masks.py`, `insid3_debias.py`, `proposals.py` (`features/`) | `run_embed.py`, `embed.def` |
| [triage/](triage/) | `protorcd_pipeline/triage/*`, `serving/session_manager.py`, `serving/crops.py` | `triage_service/`, `Dockerfile`, `k8s/` |

## Stage 1 — detect

```bash
python jobs/protorcd/detect/run_detect.py \
    --image_dir /data/images --output /data/out/proposals.coco.json [--use_sahi]
```

- SAM3 with the text prompt `visual` (broad objectness), ProtoRCD defaults: confidence
  0.2, NMS 0.4, SAHI crop 1008 / overlap 0.25 with containment suppression.
- Proposals scoring below `--score_threshold` (default **0.4**, ProtoRCD's feature-stage
  default) are not exported. This is the only score filter in the pipeline.
- Resumable: progress goes to `<output>.partial.jsonl`; re-run the same command after a
  timeout. Use `--overwrite` to start fresh (required if you change detector settings).
- Needs the gated SAM3 checkpoint from Hugging Face (`HF_TOKEN` or a warm `HF_HOME`).
- Already have ProtoRCD `*_detections.json` output? Convert it instead of re-running:
  `python jobs/protorcd/detect/export_coco.py --detections_dir DIR --images_dir IMAGES --output proposals.coco.json`

### Output: `proposals.coco.json`

Standard COCO, with ids that never change once written:

```jsonc
{
  "info": {
    "schema": "protorcd.proposals.coco/v1",
    "source_commit": "accd349",
    "score_threshold": 0.4,
    "num_images": 2, "num_proposals": 3, "num_dropped": 5,
    "detector": { "text_prompt": "visual", "confidence_threshold": 0.2, "use_sahi": false, "...": "..." }
  },
  "images": [
    { "id": 1, "file_name": "site_a/IMG_0001.jpg", "width": 4000, "height": 3000 }
  ],
  "annotations": [
    { "id": 1, "image_id": 1, "category_id": 1, "bbox": [812, 455, 230, 160],
      "area": 36800.0, "iscrowd": 0, "score": 0.83,
      "segmentation": { "size": [3000, 4000], "counts": "..." }   // only with --return_masks
    }
  ],
  "categories": [ { "id": 1, "name": "proposal", "supercategory": "object" } ]
}
```

- `file_name` is relative to `--image_dir`, using forward slashes.
- `bbox` is `[x, y, w, h]` in integer pixels, rounded exactly as ProtoRCD does.
- Every proposal is `category_id: 1` (`proposal`). Species and background labels come
  from triage, where background is class `0`.

## Stage 2 — embed

```bash
python jobs/protorcd/embed/run_embed.py \
    --coco /data/out/proposals.coco.json --image_dir /data/images \
    --output_dir /data/out/embeddings --models dinov3 bioclip \
    --dinov3_weights /weights/dinov3_vith16plus_pretrain_lvd1689m-7c1da9a5.pth
```

- **DINOv3** (background evidence): `dinov3_vith16plus`, crop resized to 1024×1024, mean
  of last-layer patch features, L2-normalized. Weights are gated. On OSC the default path
  baked into ProtoRCD's `dinov3.py` works; elsewhere pass `--dinov3_weights`.
- **BioCLIP** (species evidence): `pybioclip` `BaseClassifier` image features,
  L2-normalized. The exact model and `pybioclip` version are recorded in `meta`.
- Every annotation in the COCO file is embedded. A proposal is skipped (and listed)
  only if its crop is empty, or its image is missing.
- Re-running skips models whose output already exists (`--overwrite` to redo).

### Output: `<model>_<region>.npz` (e.g. `dinov3_box.npz`, `bioclip_box.npz`)

| Key | Shape / type | Meaning |
|---|---|---|
| `embeddings` | `(N, D)` float32 (float16 with `--dtype float16`) | one L2-normalized row per proposal |
| `annotation_ids` | `(N,)` int64 | COCO `annotations[].id` of each row, which is **the join key** |
| `skipped_annotation_ids` | `(M,)` int64 | proposals with no usable crop |
| `meta` | 0-d string (JSON) | see below |

`meta` fields: `schema` (`protorcd.embeddings/v1`), `model`, `region`, `embedding_dim`,
`dtype`, `normalized`, `coco_file`, **`coco_sha256`**, `num_annotations`,
`num_embedded`, `num_skipped`, `num_missing_images`, `source_commit`, `torch_version`,
plus model provenance (`dinov3_model_size`, `dinov3_image_size`, `dinov3_weights` /
`bioclip_model`, `pybioclip_version`).

Read it without pickle:

```python
z = np.load("dinov3_box.npz")
meta = json.loads(str(z["meta"]))
```

## Stage 3 — the triage service

[triage/](triage/) is the WebSocket service that runs the human-in-the-loop loop on these
files; see [triage/README.md](triage/README.md). When it loads a dataset it:

1. Checks that both `.npz` `meta.coco_sha256` values equal the sha256 of the COCO file,
   and rejects the dataset otherwise.
2. Joins on `annotation_ids`, never on row order. Only ids present in **both** files enter
   the pool (a proposal skipped by either model is reported as `not_embedded`).
3. Builds ProtoRCD's `ProposalPool` directly; no feature-store directory is needed:

```python
ids = np.intersect1d(dino["annotation_ids"], bioclip["annotation_ids"])  # sorted
bg = dino["embeddings"][index_of(dino["annotation_ids"], ids)].astype(np.float32)
fg = bioclip["embeddings"][index_of(bioclip["annotation_ids"], ids)].astype(np.float32)
pool = ProposalPool(bg_x=l2_normalize(bg), fg_x=l2_normalize(fg),
                    proposal_ids=ids.tolist(), metadata=[coco_row[i] for i in ids])
```

Each `metadata` row carries `image_id`, `file_name` and `bbox_xywh` from the COCO file,
so crops can be shown to the reviewer.

## Running it from Smart Labeler

In the dashboard, **New Pipeline → Detection approach → ProtoRCD** creates a pipeline
with three steps:

1. **Configure jobs** (`/protorcd/configure/:id`). First the proposal job (image
   directory → `proposals.coco.json`), then embedding jobs, pre-filled from it. Each
   embedding job runs the models you select: both DINOv3 and BioCLIP in one job, or one
   job per model so they run in parallel on separate GPUs. After a job is submitted,
   the form pre-selects whichever model still has no job. Every job shows live Tapis
   status and logs.
   - **When triage can start:** a finished DINOv3 file and a finished BioCLIP file must
     embed the same proposals file. They can come from any jobs; the newest finished
     pair is used.
   - **Sessions keep their inputs:** each session remembers the files it was started
     with, so later embedding jobs do not change a session in progress.
   - **All options:** each step's "All options" section sets every flag of
     `run_detect.py` / `run_embed.py`, in both run modes. For detect: several text
     prompts, box size limits, tile overlaps, SAHI merge thresholds, a YAML config,
     torch.compile, start over, keep checkpoint and log level. For embed: device,
     debiasing SVD rank, recompute and log level.
   - **Run it yourself:** each step can be run on the cluster without Tapis. Enter the
     Slurm account, partition, GPUs, extra Slurm flags and `module` lines, then
     "Generate scripts". Two scripts are generated (`server/protorcd_scripts.py`), each
     downloaded with a one-line `curl` that needs no login:
     - **Batch:** `sbatch protorcd-<step>.sbatch`. Slurm writes `protorcd-<step>-<job id>.log`
       where you submitted it.
     - **Interactive:** `bash protorcd-<step>.sh`. From a login node it asks Slurm for a
       node (`srun --pty`) and streams the log to your terminal. On a node you already
       hold it runs straight away; `--here` skips Slurm.
     - **What both scripts do:** pull the step's image once with Apptainer, by default
       `oras://ghcr.io/icicle-ai/protorcd-{detect,embed}:1.0.0`, cached under
       `$HOME/.protorcd/images`. Then check the inputs, run the container with them
       bind-mounted, and save a log under `<output>/logs/`.
     - **Paths:** resolved against the Tapis system's root directory.
     - **No secrets:** a script never contains your Hugging Face token. SAM3 reads
       `$HF_TOKEN` or the token `hf auth login` saved on the cluster.
     - **Continuing in Smart Labeler:** a detect script pre-fills the embedding step. An
       embed script that ran both models offers "Use these outputs for triage".
   - **Files you already have:** if the proposals COCO file and both `.npz` files were
     made some other way, point to them under "Already have proposals and embeddings?"
     and skip the jobs. While they are set, triage uses them instead of the jobs'
     outputs. Exports are saved next to the BioCLIP file unless you choose a folder. The
     triage service checks that both files hold the right model and embed that COCO file.
2. **Human in the loop** (`/protorcd/triage/:id`). Enter the classes you expect and the
   triage settings (rounds, batch size, calibration size, seed), then start or resume a
   session.
   - **Rounds are a target, not a limit.** The counter shows rounds completed of the
     target, and the batch of the last planned round is marked. When the target is
     reached and proposals are still deferred, a notice offers to add rounds. Additions
     accumulate: 5 planned plus 5 added reads "6 / 10" on the next round, with
     "5 planned + 5 added" under it.
   - **Adding classes:** the label palette has an "Add a class" box (in the right-hand
     bar of the Images view, and in the Crops view's toolbar). The new class gets the next
     id and becomes the active class. It lasts for the rest of the session. When the
     session is resumed it is saved to the pipeline's settings, so the next session
     starts with it.
   - **Labelling:** batches arrive over the WebSocket. Pick a class in the palette, or
     press the key shown on its button: 0 is background and 1–9 are the first nine
     classes. From the tenth class on, each gets the first free letter of its name
     (heron is H; N and O are never used). Then click proposals to label them; clicking again clears the label. Two views share the same labels, so you can switch mid-batch:
     - **Images** (default): the annotator's canvas, with only the batch's boxes on
       the image. The list on the left holds the images in this batch and how many
       boxes each still needs; press N for the next one. Drag to pan, scroll to zoom.
     - **Crops:** every proposal in the batch as a crop, quickest for easy batches.
   - **Images load in the browser** from the HPC system through Tapis
     (`client/app/components/ProtoRCD/imageStore.ts`):
     - A batch's images start downloading as soon as it arrives, the one on screen first.
     - Downloads are kept in the browser's Cache Storage (the newest 500), so a reload
       or a resumed session doesn't fetch them again.
     - The Images view shows a copy downscaled to 2048 px on the long side. Crops are
       cut once from the original.
     - Downloads that fail with a temporary error (no response, 429 or 5xx) are retried
       automatically, after 1, 3 and 8 seconds. If an image still fails, the page says why
       (not found, no permission, login expired, cannot decode). One **Retry** button asks
       again for every failed image.
     - To see where the time goes, run `protorcdImageStats()` in the browser console.
       It shows download sizes and times, time waiting in the queue, and decode times.
   - **When the rounds are done:** draw a blind spot-check sample, add rounds if the
     accuracy is too low, then review the results in the annotator. You can
     also download the triage's own COCO export or save it next to the embeddings on HPC.
3. **Review** (`/protorcd/review/:id`). The session's results open in the shared image
   annotator, where you can confirm, relabel, resize, delete or flag every box, then save
   and export.
   - **Opening a review** ("Open in the annotator") writes a review file next to the
     embeddings, `triage_<session>.review-<time>.coco.json`, and points the pipeline's
     annotator configuration at it. Boxes are flagged by what still needs a person:
     - **auto-decided:** the triage labelled the box on its own and no spot check covered
       it. Removing the flag confirms it.
     - **Needs Review:** the triage never decided the proposal (deferred or not embedded).
       It is labelled `unknown`; give it a class or delete it.
     - Boxes you labelled or spot-checked carry no flag. Background boxes are left out
       unless you ask for them.
   - **Your edits** go into the review file through the annotator's Save. "Continue
     reviewing" reopens that file. "Start a fresh review" writes a new file from the
     triage results and leaves the old one untouched.
   - **Folders:** images in sub-folders appear once you open those folders in the
     annotator's File Explorer.

The backend (`server/protorcd.py`, routes under `/protorcd/…`) does four things:
- submits the jobs, and picks the triage files: the user's own files when set
  (`PUT`/`DELETE /protorcd/:id/triage/files`), otherwise the finished embedding jobs'
  outputs (`GET /protorcd/:id/triage/inputs` reports which, or why triage cannot start yet);
- copies those files from the HPC system to the triage service;
- hands the browser a WebSocket URL carrying a token for that one session;
- writes review files for the annotator (`POST /protorcd/:id/review`, see `review_coco`).

The service-wide `TRIAGE_API_TOKEN` stays on the server. Crops are cut in the browser
from the original images, which are fetched through Tapis, so the triage service needs
no access to the images.

Deployment settings are listed in `server/.env.example` and `k8s/server-deployment.yaml`:
- `PROTORCD_{DETECT,EMBED}_IMAGE_URI` (self-run scripts; default the ghcr.io images above)
- `PROTORCD_{DETECT,EMBED}_APP_ID` and `_APP_VERSION` (Tapis jobs; default `protorcd-detect`,
  `protorcd-embed`, `1.0.0`)
- `TRIAGE_SERVICE_URL`, `TRIAGE_PUBLIC_URL`, `TRIAGE_API_TOKEN`

The two Tapis apps use the Singularity runtime (`SINGULARITY_RUN`) with the ghcr.io image
as their `containerImage`, e.g. `oras://ghcr.io/icicle-ai/protorcd-detect:1.0.0`. Apptainer
pulls the image on the cluster and keeps it in the submitting user's own cache
(`~/.apptainer/cache`), so each user downloads it once per cluster. The job adds `--nv` and
binds its staged inputs; nothing else about the image is set per job. Because the image
tag lives in the app, publishing a new image means registering a new app version and
bumping `PROTORCD_*_APP_VERSION`.

Inputs are not copied when they are already on the exec system's filesystem (the same
system, or Pitzer, Cardinal and Ascend, which share `/fs/ess` and `/fs/scratch`).
`server/bind_inputs.py` takes them out of `fileInputs` and binds them read-only at the same
container dir instead (`--bind /fs/ess/.../images:/images:ro`), so the program is unchanged
and a large image folder or weights directory costs nothing to start. An input is still
staged when that can't be done safely: a non-Singularity app, an input the app definition
declares itself, a system `rootDir` with macros, a path containing `,`, `:` or whitespace,
or a source that doesn't exist. Any error leaves every input staged as before.

## Running as a Tapis job or on your own node

```bash
cd jobs/protorcd/detect && apptainer build protorcd_detect.sif detect.def
cd jobs/protorcd/embed  && apptainer build protorcd_embed.sif  embed.def

apptainer run --nv --env HF_TOKEN=$HF_TOKEN --bind /data protorcd_detect.sif \
    --image_dir /data/images --output /data/out/proposals.coco.json
apptainer run --nv --bind /data,/weights protorcd_embed.sif \
    --coco /data/out/proposals.coco.json --image_dir /data/images \
    --output_dir /data/out/embeddings --dinov3_weights /weights/<dinov3 checkpoint>.pth
```

A Tapis app is a thin wrapper around the same `.sif` and the same arguments, so a Tapis
run and a local run produce the same files.

Both stages log to stderr with timestamps: settings, GPU and Hugging Face status, a
progress line with an ETA every minute, and a summary of what was written. Add
`--log_level DEBUG` (or set `PROTORCD_LOG_LEVEL`) for per-image detail. The tqdm bar only
appears on a terminal, so Tapis output files stay readable.
