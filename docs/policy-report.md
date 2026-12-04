# Vertex AI pipeline isolation: setup and test report

> **Access model: group membership.** In the corporate design every person and service account gets access only as a member of a group bound once to its role or policy tag; removing the member is the revocation. This sandbox cannot create AD groups, so **direct bindings stand in for group membership** (same IAM effect, without the AD sync delay). Design: `docs/architecture/secure-ml-platform-design.md`. Diagrams: `docs/permissions-diagram.md`, `docs/end_to_end/`.

Date: 2026-12-04 · Sandbox org `example.com` · Region `us-central1` · Mock data only
Code: `infra/` (Terraform) · `data/load.sh` · `tests/run_all.sh` · `tests/pipeline/probe.py`

## 1. Result

**ds1, ds2 and ds3 are fully separated by policy tags, `actAs` and per-user buckets. 47/47 access checks and 3/3 real Vertex AI pipeline runs matched the expected matrix.**
Separation is done with 4 mechanisms (the sandbox uses direct grants where the corporate design uses group membership): tag grants, per-person runtime SA, `actAs` on own SA only, per-person bucket.

| Run (submitter → runtime SA) | client | deposits | payments | own bucket | other buckets |
|---|---|---|---|---|---|
| alice → `sa-ds1` | ✔ | ✔ | ✔ | r/w | denied |
| bob → `sa-ds2` | denied | ✔ | denied | r/w | denied |
| alan → `sa-ds3` | denied | denied | ✔ | r/w | denied |
| bob → `sa-ds1` | **submit denied** (no `actAs`) | | | | |
| alice → no SA (default Compute SA) | **submit denied** (no `actAs` on it) | | | | |

## 2. How access is set up (what to replicate in the corporate domain)

| # | Layer | Scope | Principal → role | Purpose | Terraform |
|---|---|---|---|---|---|
| 1 | Taxonomy per domain, type `FINE_GRAINED_ACCESS_CONTROL`, tag `PII` | EDW project | n/a | Without the type, tags are not enforced | `data.tf` taxonomy, policy_tag |
| 2 | Tag attached to sensitive **columns** in the table schema | table | n/a | Column-level security | `data.tf` table schema |
| 3 | `datacatalog.categoryFineGrainedReader` **directly on the tag** | policy tag | person SA **and** runtime SA of each allowed reader | Decides who reads tagged columns. Client: ds1. Deposits: ds1, ds2. Payments: ds1, ds3 | `data.tf` tag_iam_member |
| 4 | `bigquery.dataViewer` | dataset | all 6 SAs | Table read. Tags then decide columns | `data.tf` dataset_iam_member |
| 5 | `bigquery.jobUser` | AML project | all 6 SAs | Run queries | `identities.tf` |
| 6 | `aiplatform.user` | AML project | person SAs and runtime SAs | Create pipeline jobs (runtime SA needs it for child jobs) | `identities.tf` |
| 7 | `iam.serviceAccountUser` (= `actAs`) | **on the runtime SA only** | person SA → own runtime SA | Person can launch only as self | `identities.tf` |
| 8 | Bucket per person, uniform access, public access prevention | bucket | `storage.objectAdmin` to own runtime SA only | Pipeline root and results | `identities.tf` |
| 9 | Run record labels `requester`, `owner` | pipeline job | set by launcher | Ties a run to a person in audit | `probe.py` |

Notes for the Cloud team:
- Tag grants are per tag. Joiner/leaver = edit every tag the person holds (13 IAM entries for 3 people here).
- The policy-tag IAM limit is 1,500 principals per tag.
- The admin needs the same reader role on a tag to `INSERT` mock rows into tagged columns (`admin_loader` in `data.tf`).
- Propagation of new IAM and impersonation grants took about 1–2 minutes.

## 3. Test results

| ID | Test | Result |
|---|---|---|
| T1 | Tagged-column read per person and runtime SA vs. matrix (18 checks) | 18/18 |
| T1b | Untagged column readable by all (3) | 3/3 |
| T1c | `SELECT *` fails for bob, works for alice (2) | 2/2 |
| T2 | `actAs`: own runtime SA yes, others no (9) | 9/9 |
| T3 | Bucket list per SA, persons have no storage access, cross-write denied (15) | 15/15 |
| P1 | Real pipeline as each runtime SA reads only its tags and writes only its bucket (3 runs) | 3/3 match matrix |
| P2 | bob launches as `sa-ds1` | Denied: "no permission to act as service_account" |
| P3 | Launch with no `service_account` | Denied: needs `actAs` on the default Compute SA |
| P5 | Audit: BigQuery logs show `sa-ds2` denied reads (code 7) | Evidence found |
| P6 | Audit: `CreatePipelineJob` logs show submitter and denied attempts (codes 3, 6) | Evidence found |
| P7 | Run record carries `serviceAccount` and `requester` label | Yes |

## 3b. tokenCreator and actAs bypass tests (`tests/tokencreator.sh`, grants temporary and reverted)

| ID | Test (bob is NOT entitled to client data or `pl-ds1`) | Result |
|---|---|---|
| A0 | bob mints a token for `sa-ds1`, no grant | Denied |
| A1 | Same after `tokenCreator` on `sa-ds1` | Allowed |
| A2 | bob as `sa-ds1` reads client `full_name` | **Allowed (bypass)** |
| A3 | bob as `sa-ds1` lists `pl-ds1` | **Allowed (bypass)** |
| A4 | `sa-ds1` holds `actAs` on itself | No (needs `serviceAccountUser` on itself if launched with its own token; verify) |
| B1 | bob given `actAs` only, launches a pipeline as `sa-ds1` | **Submitted (bypass)** |
| B2 | That run read client, deposits and payments | All allowed |
| C | `roles/editor` and `roles/owner` | **Both include `iam.serviceAccounts.actAs`** |
| A5/B3 | After revoke | Still allowed for 2.5+ min, denied later. **Revocation lag is several minutes.** Verified denied afterwards |

Conclusion: `tokenCreator` or `actAs` on a runtime SA equals full access to everything that SA can read. No human should hold either, and basic Owner/Editor roles must not be given to people.

**State after this test:** the admin's `tokenCreator` on all SAs and the stand-in people's `aiplatform.user` and `actAs` were removed (Terraform switches `harness_impersonation` and `persons_can_launch`, both default off). All three runtime-SA IAM policies are empty. Result datasets `res_dsN` were added for results delivery. Real users: `infra/real_users.tf`. Guardrails for the colleague: `infra/folder-policies/` (draft, unapplied). See `docs/colleague-test-plan.md`.

## 4. Findings and risks

| Sev | Finding | Impact | Fix for corporate |
|---|---|---|---|
| **High** | Run **metadata is visible across users.** bob (only `aiplatform.user`) listed and could open alice's and alan's runs (parameters, graph) | No data leak, but run names, parameters and logs are shared inside one project | Never put sensitive values in parameters or logs. For hard isolation use one runtime project per person or team |
| **High** | Default Compute SA holds **`roles/editor`** on the project | Any workload that can act as it reads all buckets in the project. Blocked today only because nobody has `actAs` on it | Org policy `iam.automaticIamGrantsForDefaultServiceAccounts`, or strip Editor. **Not testable here (no org-policy rights)** |
| **Medium** | **Project Owner bypasses all bucket isolation** (admin read `pl-ds2`) | Owners and folder admins can read every person's results. `other-folder-admin@` is folder admin on the parent folder and could grant himself access | Deny policies (not testable here), keep Owner off prod, break-glass only |
| Medium | Tag grants are direct and per-principal (sandbox only) | Drift and audit effort grow with people and tags | **Adopted:** groups per tag (people and `-SVC`), bound once; access = membership; removal = revocation (tests R0–R10) |
| Low | SDK warns that the submitter cannot `storage.buckets.get` the pipeline root | Cosmetic, the run still works | Ignore, or add a custom role with `storage.buckets.get` |
| **High** | Anyone holding `tokenCreator` or `actAs` on a runtime SA, or basic Owner/Editor, bypasses all separation (section 3b) | Full access to that SA | No human holds these. Deny policies as backstop |
| Medium | IAM revocation takes several minutes to take effect | Leaver access lingers | Plan for it, record the time, remove tag grants first |
| Info | Parallel submits collide on the default job ID | Test-harness problem | Set a unique `job_id` (done) |

## 5. Not tested (and why)

- **Org/folder policies and deny policies:** no `orgpolicy.policyAdmin` or `iam.denyAdmin` on the sandbox folder (skipped by decision). Needed for: key-creation off, default-SA Editor removal, "no human reads the bucket even as Owner".
- **VPC Service Controls**, GitHub Actions launch path (WIF), Prod separation, group-based tag grants: out of the revised scope.
- **Human-only behavior:** Console, Workbench, 2-step verification. People were simulated by service accounts through impersonation, with no keys.
- **Test-only grant to remove for corporate:** the admin holds `tokenCreator` on all `user-*` and `sa-ds*` SAs (`identities.tf`, marked TEST HARNESS ONLY).

## 6. Corporate migration checklist

1. Create one taxonomy per domain with `FINE_GRAINED_ACCESS_CONTROL`, and attach tags to columns in table schemas (not in DDL).
2. Bind `categoryFineGrainedReader` on each tag **once** to its data groups (`GCP-DATA-<DOMAIN>-PII-READ` and `-SVC`). Access is then managed only by group membership.
3. Create one runtime SA per person (or per pipeline), with `serviceAccountUser` only for its owner.
4. Create one bucket per person with an object role for that runtime SA only.
5. Give people `aiplatform.user` only if they launch directly. Otherwise launch from CI and give people `aiplatform.viewer` only.
6. Remove Editor from the default Compute SA, via org policy.
7. Add deny policies for bucket and run-data access to humans.
8. Label every run with the requester and request ID. Keep audit logs.
9. Keep sensitive values out of pipeline parameters and logs.
