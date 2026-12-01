# protorcd_pipeline.triage — Resolve / Clear / Defer

The human-in-the-loop triage from the ProtoRCD paper, copied unchanged from commit
`accd349`. Pure numpy and scikit-learn: no torch, no GPU. It never reads ground truth;
labels arrive through a `LabelProvider`.

## How a session runs

1. **Calibration bank.** A random set of proposals (100 by default) is labelled by a
   person, set aside for good, and used to pick the rule's thresholds by leave-one-out.
2. **Rounds.** Each round:
   - picks a batch of the remaining proposals for review (density-moderated k-center);
   - asks for their labels, which join the support set;
   - runs the rule over everything still remaining, and retires what it decides.
3. **Invariant.** Every round, reviewed ∪ auto-decided ∪ remaining = the kept pool, with
   no overlap. Only reviewed proposals ever become support; auto-decisions are never used
   as supervision.

The rule, for each remaining proposal, from its k nearest reviewed neighbours:
- **Clear** (background): enough DINOv3 neighbours are background, and the BioCLIP
  foreground vote doesn't strongly object.
- **Resolve** (species): one BioCLIP species wins with enough votes, has at least two
  reviewed examples, and its best similarity clears that class's floor.
- **Defer**: anything else goes back to a person.

Background is always class `0`; species are positive integers.

## Files

| File | What it holds |
|---|---|
| `__init__.py` | The public API (see its docstring) |
| `pool.py` | `ProposalPool`: the two embedding matrices plus proposal metadata. Its feature-store loaders are ProtoRCD's; the service builds pools from the `.npz` files instead |
| `acquisition.py` | Density estimates and the acquisition policies (`random`, `kcenter`, `density_balanced_kcenter`) |
| `triage.py` | `TriageRule` and `guarded_triage`, the decision itself |
| `calibration.py` | `calibrate_rule`: leave-one-out choice of `k`, `tau_fg`, `tau_bg`, `tau_veto` on the calibration bank |
| `labels.py` | Label providers: `CallbackLabelProvider` (UI), `FileLabelProvider` (JSON exchange), `GTLabelProvider` (offline evaluation only) |
| `session.py` | `TriageSession`, the round loop, and `PROTOCOL_PRESETS` |

## Protocol

The service always runs `TriageSession.for_protocol("split_no_veto", …)`, the paper's
headline setting:
- Resolve is tried before Clear, and the BioCLIP veto is off.
- Calibration uses a semantic supermajority over `k ∈ {5, 7, 9, 11}`.
- Acquisition is density-balanced k-center on the BioCLIP embeddings, in batches of 50.

The run is deterministic for a given pool, seed and sequence of labels. The service
relies on this to rebuild sessions from their journals after a restart.

## Use without the service

```python
from protorcd_pipeline.triage import TriageSession, CallbackLabelProvider

provider = CallbackLabelProvider(lambda ids: ask_a_person(ids))  # {proposal_id: label}
session = TriageSession.for_protocol("split_no_veto", pool, provider, seed=3)
session.build_calibration_bank(size=100)
while not session.finished:
    info = session.step()          # acquire, label, triage, retire
```
