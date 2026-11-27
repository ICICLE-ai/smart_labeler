# triage_service — the FastAPI / WebSocket service

Our code: the HTTP and WebSocket service that Smart Labeler talks to during triage. It
wraps ProtoRCD's algorithm ([../protorcd_pipeline/](../protorcd_pipeline/)) and session
runner ([../serving/](../serving/)) without changing them. How to run it, its settings,
and the message protocol are in [../README.md](../README.md).

```bash
uvicorn triage_service.app:app --host 0.0.0.0 --port 8000 --workers 1
```

## Modules

| File | What it does |
|---|---|
| `app.py` | `create_app()`: HTTP routes, the WebSocket endpoint, token checks, error mapping, and log redaction of tokens. `SessionHub` broadcasts session events to every socket connected to a session |
| `config.py` | `Settings`, read from `TRIAGE_*` and S3 environment variables, plus the data folder layout |
| `datasets.py` | Loads a dataset: checks that both `.npz` files name the COCO file's sha256, joins rows on annotation id, keeps proposals embedded by both models. `DatasetStore` registers datasets and keeps a few loaded in memory |
| `sessions.py` | `LiveSession` / `SessionService`: a `ManagedSession` plus its journal, label validation against the session's taxonomy, adding classes, raising the round target, blind validation with Wilson intervals, decisions and the COCO export |
| `storage.py` | Where files come from: `s3://` URIs (boto3) or local paths under `TRIAGE_ALLOWED_LOCAL_ROOTS`, with path-traversal checks. `S3ImageCache` caches images fetched for crops |
| `schemas.py` | Pydantic models for the HTTP API and every WebSocket message (served at `/openapi.json` and `GET /ws-protocol`) |

## Routes

| Method and path | Purpose |
|---|---|
| `GET /healthz` | Liveness, no token needed |
| `GET /datasets`, `POST /datasets` (multipart), `POST /datasets/register` (JSON) | List, upload, register by URI |
| `GET` / `DELETE /datasets/{id}` | One dataset |
| `GET /datasets/{id}/crops/{proposal_id}` | A proposal's crop as JPEG (needs an `image_root`) |
| `POST /sessions`, `GET /sessions` | Create a session (returns once the calibration batch is ready); list sessions |
| `GET` / `DELETE /sessions/{id}` | Session state; delete |
| `GET /sessions/{id}/decisions` | Every proposal's status and label |
| `GET /sessions/{id}/export` | COCO export of the results |
| `GET /ws-protocol` | The WebSocket message schemas |
| `WS /ws/sessions/{id}` | The labelling loop |

The full schemas are at `/docs`.

## Authentication

When `TRIAGE_API_TOKEN` is set, every call needs it, as `Authorization: Bearer …` or
`?token=…`. Each session also gets its own `session_token`, which opens that session's
WebSocket and nothing else. Smart Labeler's backend keeps the service token and gives the
browser only a session token.

## Data folder (`TRIAGE_DATA_DIR`)

```
datasets/<dataset_id>/dataset.json           summary, taxonomy, file locations
datasets/<dataset_id>/proposals.coco.json     \
datasets/<dataset_id>/dinov3.npz               > uploaded or downloaded from S3
datasets/<dataset_id>/bioclip.npz             /
sessions/<session_id>.json                    the journal
image_cache/                                  images fetched from S3 for crops
```

Files registered from an allowed local path are read in place, not copied.

A journal holds the session's config, its classes (the dataset's plus any added during
the session), the round plan, every accepted label submission, round summaries,
validations and the session token. It holds no numpy state. After a restart, a session is
rebuilt by replaying its submissions into a fresh `ManagedSession`; because the triage is
deterministic, the replay must reproduce the recorded batches, or `RestoreError` is
raised. This is why the service must run one worker and one replica.

`triage_data/` in this folder is the local default and is git-ignored.
