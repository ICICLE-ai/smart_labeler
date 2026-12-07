"""
Stands in for the detect and embed environments in tests: called as
`<stub> <run_detect.py|run_embed.py> <args...>`, it writes files shaped like the
real stages' outputs (see jobs/protorcd/triage/tests/conftest.py), with no torch.

SL_STUB_SLEEP makes it run that many seconds first (to test cancelling).
"""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}


def detect(argv):
    p = argparse.ArgumentParser()
    p.add_argument("--image_dir", type=Path)
    p.add_argument("--output", type=Path)
    args, _ = p.parse_known_args(argv)
    images = sorted(x for x in args.image_dir.rglob("*") if x.suffix.lower() in IMAGE_EXTENSIONS)
    rng = np.random.default_rng(0)
    anns = []
    for idx in range(160):
        anns.append({"id": idx + 1, "image_id": idx % len(images) + 1, "category_id": 1,
                     "bbox": [int(rng.integers(0, 50)), int(rng.integers(0, 50)), 20, 20], "area": 400.0,
                     "iscrowd": 0, "score": 0.9})
    coco = {"info": {"schema": "protorcd.proposals.coco/v1"},
            "images": [{"id": i + 1, "file_name": x.relative_to(args.image_dir).as_posix(), "width": 80,
                        "height": 80} for i, x in enumerate(images)],
            "annotations": anns, "categories": [{"id": 1, "name": "proposal"}]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(coco))
    print(f"wrote {len(anns)} proposals to {args.output}")


def _npz(path, model, emb, ids, sha):
    meta = {"schema": "protorcd.embeddings/v1", "model": model, "region": "box", "embedding_dim": emb.shape[1],
            "dtype": "float32", "coco_sha256": sha, "coco_file": "proposals.coco.json",
            "num_embedded": int(ids.size), "num_skipped": 0}
    np.savez(path, embeddings=emb.astype(np.float32), annotation_ids=ids.astype(np.int64),
             skipped_annotation_ids=np.zeros(0, np.int64), meta=np.array(json.dumps(meta)))


def embed(argv):
    p = argparse.ArgumentParser()
    p.add_argument("--coco", type=Path)
    p.add_argument("--output_dir", type=Path)
    p.add_argument("--models", nargs="+")
    p.add_argument("--region", default="box")
    args, _ = p.parse_known_args(argv)
    sha = hashlib.sha256(args.coco.read_bytes()).hexdigest()
    ids = np.array([a["id"] for a in json.loads(args.coco.read_text())["annotations"]])
    rng = np.random.default_rng(1)
    labels = ids % 4
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for model in args.models:
        dim = 16 if model == "bioclip" else 24
        centers = rng.normal(size=(4, dim)) * 3
        _npz(args.output_dir / f"{model}_{args.region}.npz", model,
             centers[labels] + 0.1 * rng.normal(size=(ids.size, dim)), ids, sha)
        print(f"wrote {model}")


def main():
    script, argv = Path(sys.argv[1]).name, sys.argv[2:]
    time.sleep(float(os.environ.get("SL_STUB_SLEEP", "0")))
    if "--device" in argv:
        print(f"device {argv[argv.index('--device') + 1]}")
    {"run_detect.py": detect, "run_embed.py": embed}[script](argv)


if __name__ == "__main__":
    main()
