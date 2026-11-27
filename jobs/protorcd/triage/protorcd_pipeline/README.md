# protorcd_pipeline — the ProtoRCD triage algorithm

ProtoRCD's stage-3 code, copied unchanged from commit `accd349` (BSD-3-Clause, see
[../LICENSE](../LICENSE)). It keeps ProtoRCD's package name so its imports work as they
are. Only the `triage` subpackage is included: detection and features live in
[../../detect/](../../detect/) and [../../embed/](../../embed/).

- [triage/](triage/): acquisition, the Resolve / Clear / Defer rule, its calibration, and
  the round loop. See [triage/README.md](triage/README.md).

Do not edit these files. The service in [../triage_service/](../triage_service/) wraps them;
any change in behaviour belongs there.
