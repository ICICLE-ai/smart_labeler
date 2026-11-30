# ProtoRCD triage service

Stage 3: the human-in-the-loop **Resolve / Clear / Defer** loop as a WebSocket service,
meant to run on NRP. It takes the stage-1 COCO file and the two stage-2 `.npz` files
(see [../README.md](../README.md)), runs ProtoRCD's `split_no_veto` protocol, and sends
batches of proposals to the reviewer until the round budget is spent.

| Path | What |
|---|---|
| [`protorcd_pipeline/triage/`](protorcd_pipeline/triage/README.md) | ProtoRCD triage core, copied unchanged (`accd349`). Pure numpy + scikit-learn. |
| [`serving/`](serving/README.md) | ProtoRCD `session_manager.py` (worker thread + label queue) and `crops.py`, copied unchanged |
| [`triage_service/`](triage_service/README.md) | Ours: FastAPI app, WebSocket protocol, datasets, journals, validation, export |
| [`tests/`](tests/README.md) | End-to-end tests over synthetic stage-1/2 files |
| `Dockerfile`, [`scripts/`](scripts/), [`k8s/`](k8s/README.md) | Container, build and deploy scripts, and NRP and AWS manifests |

## Run it

```bash
cd jobs/protorcd/triage
pip install -r requirements.txt
uvicorn triage_service.app:app --host 0.0.0.0 --port 8000 --workers 1
# or
docker build -t protorcd-triage . && docker run -p 8000:8000 -v $PWD/triage_data:/data protorcd-triage
```

API docs: **`/docs`** (Swagger UI), `/redoc`, `/openapi.json`. The WebSocket messages
are listed there as `WsClientMessage` / `WsServerMessage` schemas, and at `GET /ws-protocol`.

Tests: `pip install -r requirements-dev.txt && pytest`

### Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `TRIAGE_DATA_DIR` | `./triage_data` (`/data` in the image) | Datasets, session journals, image cache. Use a persistent volume. |
| `TRIAGE_API_TOKEN` | unset | Shared token. When set, every call needs `Authorization: Bearer …` or `?token=…`. |
| `TRIAGE_ALLOWED_LOCAL_ROOTS` | unset (disabled) | Colon-separated dirs that `POST /datasets/register` may read in place |
| `S3_ENDPOINT_URL` + `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | unset | S3-compatible store (e.g. NRP Ceph) for `s3://` datasets and image roots |
| `TRIAGE_CORS_ORIGINS` | unset | Comma-separated browser origins (the Smart Labeler client) |
| `TRIAGE_IMAGE_CACHE_MB` | 2048 | Local cache for images fetched from S3 for crops |
| `TRIAGE_POOL_CACHE_SIZE` | 2 | Datasets kept loaded in memory |
| `TRIAGE_LOG_LEVEL` | INFO | `DEBUG` adds every WebSocket message and cache hit. Tokens in URLs are masked in uvicorn's access log |

**Run exactly one worker and one replica.** Live sessions are in the process's memory.
Restarts are still safe, because every accepted batch of labels is journalled and the
session is rebuilt by replaying them (the triage is deterministic). The first request
after a restart pays that replay cost.

## Workflow

1. **Register a dataset.** Either:
   - `POST /datasets` as multipart: `name`, `coco`, `dinov3`, `bioclip` files, plus
     optional `image_root` and `labels` (taxonomy JSON such as `{"1": "deer", "2": "fox"}`).
   - `POST /datasets/register` with JSON: `s3://` URIs or allowed local paths.

   The server checks that both `.npz` files name the COCO file's sha256, joins them on
   annotation id, and keeps proposals embedded by both models. With an `image_root`, every
   proposal gets a `crop_url` (`GET /datasets/{id}/crops/{proposal_id}` → JPEG).
2. **Create a session**: `POST /sessions {"dataset_id", "seed", "batch_size",
   "calibration_size", "max_rounds"}`. It returns once the calibration batch is ready, with
   `websocket_path`.
3. **Label over the WebSocket** `/ws/sessions/{session_id}` (add `?token=…` if auth is on).

## WebSocket protocol

JSON text frames, each with a `type`.

On connect the server sends `state`, then the pending `batch` and any pending
`validation_batch`. Reconnecting therefore resumes exactly where the reviewer was.
Session events are broadcast to every client connected to the session. `error` and
`pong` go only to the sender.

| Client → server | Fields | Effect |
|---|---|---|
| `submit_labels` | `batch_id`, `labels {proposal_id: label}` | Answer the pending batch (all of it). `0` = background. |
| `extend_rounds` | `additional_rounds` | Raise the round target (`max_rounds`), while running or after stopping at it. `state.round_plan` lists the first target and each addition |
| `add_label` | `name` | Add a class to this session under the next free id. Rejected if empty or a duplicate (case-insensitive, `background` included). Replies with `state`, whose `labels` include it |
| `request_validation` | `sample_size` | Random blind sample of auto-decided proposals |
| `submit_validation` | `validation_id`, `labels` | Your labels for that sample |
| `get_state` / `ping` | | Reply with `state` / `pong` |

| Server → client | When |
|---|---|
| `state` | On connect, as soon as a submission is accepted (`status: "advancing"`), and after every change |
| `batch` | Proposals to label: `batch_id`, `phase` (`calibration`/`review`), `round`, `proposals[]` with `bbox_xywh`, `file_name`, `crop_url` |
| `calibrated` | The calibration bank is labelled; carries the calibrated rule |
| `round_result` | A review round finished: `acquired`, `retired` (auto-decided this round), `counts`, `remaining` |
| `finished` | `reason`: `max_rounds` (can extend) or `pool_exhausted` |
| `validation_batch` / `validation_result` | Spot-check sample, then agreement, accuracy, a 95% Wilson interval, and a split by Resolve vs Clear |
| `error` | `code`: `stale_batch`, `invalid_labels`, `invalid_message`, `not_allowed`, `session_failed`, `not_found`, `internal` |

A typical loop:

```text
← state, batch(calibration, 100 proposals)
→ submit_labels
← state(advancing), calibrated, batch(review, round 1), state
→ submit_labels
← state(advancing), round_result(round 1), batch(round 2), state
…
← round_result(round N), finished(max_rounds), state
→ request_validation(50)      ← validation_batch
→ submit_validation           ← validation_result (accuracy 0.94, ci95 [0.84, 0.98]), state
→ extend_rounds(3)            ← batch(round N+1), state            (if not satisfied)
```

A rejected submission (stale `batch_id`, missing or extra proposals, a class outside the
taxonomy) returns `error` and consumes nothing.

## How to decide when to stop

The paper's 80% figure came from ground truth, which a live session doesn't have. So
the session runs to a **user-chosen round target (`max_rounds`)**, which can be raised at
any time, and the reviewer then **validates**:

- **Use the validation result, not per-round numbers.** Review batches are drawn only
  from *deferred* proposals, so the rule never auto-decided anything the reviewer labels
  during rounds. The spot check is the only unbiased measure of the auto-decisions.
- **Validation is blind.** Predictions are withheld from `validation_batch`.
- **Validation labels don't change the triage.** They correct the export but are never
  added to the prototype bank, so the triage stays ProtoRCD's algorithm.
- **Not satisfied?** Send `extend_rounds` and keep labelling, then validate again.
  Cumulative accuracy covers every validation so far.

## Results

- `GET /sessions/{id}/decisions`: every proposal's status (`calibration`, `reviewed`,
  `auto_resolve`, `auto_clear`, `deferred`, `not_embedded`), its final label, and the
  per-round history.
- `GET /sessions/{id}/export`: a COCO file of the labelled objects. The final label is
  the human label if there is one, otherwise the validation correction, otherwise the
  auto decision. Each annotation records its `triage.source`.
  - Background is left out unless `?include_background=true`.
  - Deferred proposals are left out.

## Deploying on NRP or AWS

```bash
scripts/build.sh 1.0.0                    # linux/amd64 image, pushed to ghcr.io
cp k8s/nrp/settings.env.example k8s/nrp/settings.env   # or k8s/aws/..., then fill it in
TRIAGE_API_TOKEN=$(openssl rand -hex 32) scripts/deploy.sh nrp   # or aws
```

Both targets run one replica with the `Recreate` strategy and a 128 Gi volume at `/data`.
NRP adds an haproxy Ingress; AWS adds a Network Load Balancer. Prerequisites, TLS on
AWS, and moving between the two: [k8s/README.md](k8s/README.md).
