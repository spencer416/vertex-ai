# Test plan v2 (scope: Vertex AI pipelines, ds1 vs ds2 vs ds3)

> **Access model: group membership.** In the corporate design every person and service account gets access only as a member of a group bound once to its role or policy tag; removing the member is the revocation. This sandbox cannot create AD groups, so **direct bindings stand in for group membership** (same IAM effect, without the AD sync delay). Design: `docs/architecture/secure-ml-platform-design.md`. Diagrams: `docs/permissions-diagram.md`, `docs/end_to_end/`.

Revised scope: no GitHub Actions, Prod, VPC-SC, groups or Cloud Identity users.

**Identities** (project `tng-aml-tqa-mlt`): people `user-alice/bob/alan` (stand-ins, driven by impersonation) and runtime SAs `sa-ds1/2/3`. Each person may `actAs` only their own SA and owns bucket `...-pl-dsN`.

**Tag matrix** (sandbox: direct `categoryFineGrainedReader` on the tag, to person SA and runtime SA, standing in for group membership)

| Tag | ds1 | ds2 | ds3 |
|---|---|---|---|
| client PII | ✔ | ✘ | ✘ |
| deposits PII | ✔ | ✔ | ✘ |
| payments PII | ✔ | ✘ | ✔ |

**Tests**: T1 tag access (person and runtime SA), T1b untagged, T1c `SELECT *`, T2 `actAs`, T3 buckets, P1 real pipeline per person, P2 launch as another person's SA, P3 launch with no SA, P5/P6 audit logs, P7 run record labels. Also checked: run visibility between users and Owner exposure.

**Run**: `tests/run_all.sh` (needs admin login and a 1–2 min wait after IAM changes). Pipelines: `.venv/bin/python tests/pipeline/probe.py ds1 as_sa`.
Results: `docs/policy-report.md`.
