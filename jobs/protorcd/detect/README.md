# detect — stage 1: SAM3 proposals → one COCO file

Runs ProtoRCD's SAM3 text-prompt detector over a folder of images and writes every
proposal into a single `proposals.coco.json`. The embed stage and the triage service read
that file. The output format is described in [../README.md](../README.md#output-proposalscocojson).

```bash
python jobs/protorcd/detect/run_detect.py \
    --image_dir /data/images --output /data/out/proposals.coco.json [--use_sahi]
```

## Files

| File | Origin | What it does |
|---|---|---|
| `run_detect.py` | ours | The command-line runner: finds images, runs the detector, checkpoints progress, writes the COCO file |
| `export_coco.py` | ours | Builds the COCO file (stable annotation ids, score filter, optional RLE masks). Also a CLI that converts ProtoRCD `*_detections.json` folders |
| `detector.py` | ProtoRCD `accd349`, unchanged | `SAM3Detector`: text prompts, batching, NMS, size filter, SAHI tiling, masks |
| `sahi_utils.py` | ProtoRCD `accd349`, unchanged | Tile slicing and merging, containment suppression |
| `utils.py` | ProtoRCD `accd349`, unchanged | `Config` (the detector defaults) and its YAML loader, image loading |
| `detect.def` | ours | Apptainer recipe for the detect image |
| `__init__.py` | ours | Makes the folder the `detect` package |

Do not edit the three ProtoRCD files. Change behaviour through `run_detect.py` or
`export_coco.py`, so the detector stays identical to the paper's.

## Options

Every flag is optional except `--image_dir` and `--output`. Unset detector flags keep
ProtoRCD's defaults (from `Config` in `utils.py`, or from `--config` when given).

| Flag | Default | Meaning |
|---|---|---|
| `--image_dir` | required | Image root, searched recursively (`.jpg .jpeg .png .tif .tiff .bmp .webp`). COCO `file_name`s are relative to it |
| `--output` | required | Path of the COCO file to write |
| `--score_threshold` | 0.4 | Proposals below this are not exported. The only score filter in the pipeline |
| `--text_prompt` | `visual` | SAM3 text prompt; repeat the flag for several prompts |
| `--confidence_threshold` | 0.2 | Detector confidence floor |
| `--nms_iou_threshold` | 0.4 | NMS IoU |
| `--batch_size` | 4 | Images (or tiles) per forward pass |
| `--min_box_size` / `--max_box_size` | none | Drop boxes smaller or larger than this, in pixels |
| `--use_sahi` | off | Tile large images |
| `--crop_size` | 1008 | SAHI tile size |
| `--overlap_h` / `--overlap_w` | 0.25 | SAHI tile overlap, vertical and horizontal |
| `--containment_thresh` | 0.85 | Merging tiles: drop a box mostly inside another… |
| `--area_ratio_thresh` | 0.6 | …if it is at most this fraction of the other's area |
| `--return_masks` | off | Also export RLE masks (needed for `embed --region mask`) |
| `--compile_model` | off | `torch.compile` the model: slower start, faster on large folders |
| `--config` | none | A ProtoRCD SAM3 YAML config; the flags above override it |
| `--sam3_source_root` | `$PROTORCD_SAM3_SOURCE_ROOT` | A source checkout holding the `sam3` package, if it is not pip-installed |
| `--overwrite` | off | Ignore the checkpoint and start over. Needed after changing detector settings |
| `--keep_partial` | off | Keep `<output>.partial.jsonl` after the COCO file is written |
| `--log_level` | `INFO` (`$PROTORCD_LOG_LEVEL`) | `DEBUG` adds per-image detail |

## Resuming

Each finished image is appended to `<output>.partial.jsonl`. Running the same command
again skips those images, so a job that hits its wall time can simply be resubmitted. A
line torn by a killed job is dropped. The checkpoint is deleted once the COCO file is
written, unless `--keep_partial` is set.

## SAM3 checkpoint

The checkpoint is gated on Hugging Face and downloaded on first use. Set `HF_TOKEN`, or
point `HF_HOME` at a cache that already holds it. The runner logs at startup whether a
token was found.

## Converting existing ProtoRCD output

If ProtoRCD's own runner already produced `<stem>_detections.json` files:

```bash
python jobs/protorcd/detect/export_coco.py \
    --detections_dir DIR --images_dir IMAGES --output proposals.coco.json [--score_threshold 0.4]
```

## Container

```bash
cd jobs/protorcd/detect && apptainer build protorcd_detect.sif detect.def
apptainer run --nv --env HF_TOKEN=$HF_TOKEN --bind /data protorcd_detect.sif \
    --image_dir /data/images --output /data/out/proposals.coco.json
```

The published image is `oras://ghcr.io/icicle-ai/protorcd-detect:1.0.0`. Smart Labeler
runs it as a Tapis job or through the scripts it generates
(`server/protorcd_scripts.py`), with the same arguments either way.
