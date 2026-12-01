# tests — end-to-end tests for the triage service

```bash
cd jobs/protorcd/triage
pip install -r requirements-dev.txt
pytest
```

No GPU, models or network are needed: `conftest.py` writes synthetic stage-1/2 files in
exactly the shape [../../detect/](../../detect/) and [../../embed/](../../embed/) produce.
- **Images:** 16 random images in two sub-folders.
- **Proposals:** 480 of them, in four well-separated groups (background plus three
  species), so the triage auto-decides plenty.
- **Embeddings:** `dinov3_box.npz` and `bioclip_box.npz` with matching `coco_sha256`.
  Their rows are in a different order, and one id is missing from BioCLIP, to prove the
  join is on annotation id.

The tests answer every batch from the known group labels.

## Fixtures (`conftest.py`)

| Fixture | Gives |
|---|---|
| `data` | Paths to the synthetic files plus the ground-truth labels (`gt`) |
| `settings` | `Settings` pointing at a temporary data folder |
| `make_client` | A factory for FastAPI `TestClient`s. Calling it again with the same settings simulates a restart |

## What `test_service.py` covers

- Registration joins on annotation id; mismatched files are refused; local-path
  registration honours `TRIAGE_ALLOWED_LOCAL_ROOTS`.
- The full WebSocket loop: calibration, rounds, `finished`, validation, `extend_rounds`,
  a restart, and the export.
- A restart in the middle of a session, followed by a reconnect that resumes the pending
  batch.
- Two clients on one session both receive broadcasts.
- An unknown session is refused over the WebSocket.
- Service token auth, and a session token that opens only its own session.
- The OpenAPI document includes the HTTP routes and the WebSocket messages.
