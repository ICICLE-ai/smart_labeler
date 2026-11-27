# embed — stage 2: one embedding per proposal

Crops every proposal in a stage-1 `proposals.coco.json` and embeds it with DINOv3 and/or
BioCLIP. Each model writes one `<model>_<region>.npz` (for example `dinov3_box.npz` and
`bioclip_box.npz`), whose rows are keyed by COCO annotation id. The triage service joins
the two files on that id. The `.npz` format is described in
[../README.md](../README.md#output-model_regionnpz-eg-dinov3_boxnpz-bioclip_boxnpz).

```bash
python jobs/protorcd/embed/run_embed.py \
    --coco /data/out/proposals.coco.json --image_dir /data/images \
    --output_dir /data/out/embeddings --models dinov3 bioclip \
    --dinov3_weights /weights/dinov3_vith16plus_pretrain_lvd1689m-7c1da9a5.pth
```

## Files

| File | Origin | What it does |
|---|---|---|
| `run_embed.py` | ours | The command-line runner: reads the COCO file, groups proposals by image, embeds, writes the `.npz` files with provenance in `meta` |
| `dinov3.py` | ProtoRCD `accd349`, unchanged | `DINOv3PatchEmbedder`: mean of last-layer patch features, optionally debiased |
| `insid3_debias.py` | ProtoRCD `accd349`, unchanged | INSID3-style removal of DINOv3's positional bias (SVD basis) |
| `bioclip.py` | ProtoRCD `accd349`, unchanged | `BioCLIPEmbedder`: `pybioclip` image features |
| `crops.py` | ProtoRCD `accd349`, unchanged | Cuts a proposal's box (or masked box) from its image |
| `masks.py` | ProtoRCD `accd349`, unchanged | Box conversion and clipping, RLE decoding |
| `proposals.py` | ProtoRCD `accd349`, unchanged | `Proposal` / `ImageInfo` types (its loaders are not used; proposals come from the COCO file) |
| `embed.def` | ours | Apptainer recipe for the embed image, with a local DINOv3 checkout at `/opt/dinov3` |
| `__init__.py` | ours | Makes the folder the `embed` package |

Do not edit the ProtoRCD files. `run_embed.py` removes this folder from `sys.path` when it
runs as a bare script, because the local `bioclip.py` would otherwise shadow the
installed `bioclip` package.

## Models

| `--models` value | Output | Used by triage for |
|---|---|---|
| `dinov3` | `dinov3_<region>.npz` | Background evidence (Clear) |
| `bioclip` | `bioclip_<region>.npz` | Species evidence (Resolve) |
| `dinov3_debiased` | `dinov3_debiased_<region>.npz` | Experiments only; triage reads `dinov3` and `bioclip` |

The default is `dinov3 bioclip`, which is what triage needs.

## Options

| Flag | Default | Meaning |
|---|---|---|
| `--coco` | required | Stage-1 proposals file |
| `--image_dir` | required | Image root that the COCO `file_name`s are relative to |
| `--output_dir` | required | Where the `.npz` files go |
| `--models` | `dinov3 bioclip` | Encoders to run, one file each |
| `--region` | `box` | `box`, or `mask` to black out pixels outside the mask (needs stage 1 `--return_masks`) |
| `--batch_size` | 16 | Crops per forward pass |
| `--device` | `cuda` | `cpu` works, slowly |
| `--dtype` | `float32` | `float16` halves the file size |
| `--dinov3_model_size` | `hugeplus` | `small`, `base`, `large` or `hugeplus` |
| `--dinov3_image_size` | 1024 | Crops are resized to this square |
| `--dinov3_repo` | `$PROTORCD_DINOV3_REPO` or `facebookresearch/dinov3` | Local checkout or GitHub repo for `torch.hub` (`/opt/dinov3` in the image) |
| `--dinov3_weights` | `$PROTORCD_DINOV3_WEIGHTS` | Checkpoint path or URL. Without it, the OSC path hard-coded in `dinov3.py` is used |
| `--svd_components` | 500 | Rank of the bias removed by `dinov3_debiased` |
| `--overwrite` | off | Recompute models whose `.npz` already exists (by default they are skipped) |
| `--log_level` | `INFO` (`$PROTORCD_LOG_LEVEL`) | `DEBUG` adds per-image detail |

## What gets skipped

Every annotation in the COCO file is embedded unless its image is missing or its crop is
empty. Skipped ids are stored in `skipped_annotation_ids`, and missing images are counted
in `meta`. Each file's `meta.coco_sha256` records which COCO file it belongs to, and the
triage service refuses files whose hashes don't match.

## Container

```bash
cd jobs/protorcd/embed && apptainer build protorcd_embed.sif embed.def
apptainer run --nv --bind /data,/weights protorcd_embed.sif \
    --coco /data/out/proposals.coco.json --image_dir /data/images \
    --output_dir /data/out/embeddings --dinov3_weights /weights/<dinov3 checkpoint>.pth
```

The DINOv3 weights are gated and not baked into the image; bind the folder that holds
them. The published image is `oras://ghcr.io/icicle-ai/protorcd-embed:1.0.0`.
