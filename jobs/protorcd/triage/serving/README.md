# serving — ProtoRCD's session runner

Two modules from ProtoRCD's own serving layer, copied unchanged from commit `accd349`.
Their docstrings mention `serving.server` and other modules; those weren't copied.
[../triage_service/](../triage_service/) replaces them.

| File | What it does | Used by the service |
|---|---|---|
| `session_manager.py` | Runs a `TriageSession` on a worker thread | Yes: `ManagedSession`, `QueueLabelProvider`, `StaleBatchError` |
| `crops.py` | `CropService`: cuts a proposal's box from an image on disk and returns a JPEG | Yes, for `GET /datasets/{id}/crops/{proposal_id}` |

## Why a worker thread

`TriageSession.build_calibration_bank()` and `step()` block until a person answers, which
can take minutes, and no web request can wait that long. `ManagedSession` therefore runs
the whole session on its own thread:
1. When the session needs labels, the thread parks inside a `QueueLabelProvider` and
   exposes the batch as a `PendingBatch`.
2. A WebSocket `submit_labels` delivers the answers.
3. The thread wakes and carries on.

The algorithm runs exactly as ProtoRCD wrote it; the thread only changes where the
waiting happens.

A submission for a batch that is no longer pending raises `StaleBatchError`, and
nothing is consumed.

Do not edit these files. Durable journals, restarts and extending rounds are added in
[../triage_service/sessions.py](../triage_service/sessions.py).
