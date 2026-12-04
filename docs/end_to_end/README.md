# End to end (TQA to production)

**Core concept: access = group membership.** Every person and every service account (SA) gets data and view access only by being in a group. Each group is bound to its role or policy tag **once**. Taking a user or SA out of the group removes the access (AD sync, up to about 1 hour, plus IAM propagation). Nobody, including Terraform, grants access to an individual.

| File | What |
|---|---|
| `../architecture/secure-ml-platform-design.md` | **Architecture and operations design** (start here) |
| `end-to-end-process.md` / `.txt` | Vertical diagram of the whole process, with the groups at each stage |
| `feature_store/`, `experiments/`, `model_registry/`, `model_endpoints/`, `notebooks/` | Per-component permission diagrams: TQA and Prod (Mermaid `.md` + plain `.txt`) and test results |
| `../permissions-diagram.md` / `.txt` | Vertex AI Pipelines |
| `test-results.md` | Summary of demo and revocation test results |

## Group catalogue (the only way to get access)

| Group (AD, synced to Cloud Identity) | Members | Bound once to | Removing a member means |
|---|---|---|---|
| `GCP-DATA-<DOMAIN>-PII-READ` | people | `categoryFineGrainedReader` on the domain's PII tag + `bigquery.dataViewer` on the domain and feature datasets | That person can no longer query the domain's data, or any table derived from it that carries the tag |
| `GCP-DATA-<DOMAIN>-PII-READ-SVC` | tenant SAs (`sa-run-<tenant>`) | same as above | That tenant's pipelines can no longer read the data |
| `GCP-ML-<ENV>-<TENANT>-DS` | tenant data scientists | `aiplatform.viewer`, `logging.viewer`, `bigquery.jobUser`, `dataViewer` on `res_<tenant>`, `notebooks.runner` (TQA) on `ml-<env>-<tenant>` | Can no longer see the tenant's runs, experiments, models, endpoints, or use its notebook |
| `GCP-ML-<ENV>-<TENANT>-INVOKERS` | application SAs | custom `tngEndpointInvoker` (predict only) on `ml-<env>-<tenant>` | The application can no longer call the tenant's endpoints |
| `GCP-ML-<TENANT>-APPROVERS` | tenant approvers | GitHub protected environment (not GCP) | Can no longer approve releases |
| `GCP-MLP-OPS` | operations | `viewer`, `logging.viewer`, `monitoring.viewer` on ML projects. **No data** | |
| `GCP-MLP-SECURITY` | security / IAM | `securityReviewer`, org policy, VPC-SC, the one-time wiring | |
| `GCP-MLP-BREAKGLASS` | none standing | elevated, via Privileged Access Manager, time-boxed | |

**Wiring, set once per tenant by the IAM team (not group-based, gives no data access):**
- `sa-ci-<tenant>` actAs on its own `sa-run-` and `sa-serve-<tenant>`.
- WIF: the tenant's GitHub repo and environment → `sa-ci-<tenant>`.
- Each tenant SA gets write access to its own bucket, `feat_<tenant>` and `res_<tenant>`.
- The Vertex AI service agent gets `dataViewer` on the feature datasets (metadata only).

**Sandbox mapping:** the sandbox cannot create AD groups. A direct binding on the policy tag or dataset stands in for group membership, and removing that binding stands in for removal from the group (same IAM effect, without the sync delay). Stand-ins: `user-alice` / `user-bob` / `user-alan` are people; `sa-ds1/2/3` are `sa-run-<tenant>`; `sa-ci-launch` is `sa-ci-<tenant>`.

## TQA vs Production

| | TQA (dev / R&D) | Production |
|---|---|---|
| People | Explore in notebooks, view runs and results, review code. All through the tenant and data groups | **No groups give people access.** Break-glass only, logged |
| Notebooks (Workbench) | One per person, created by the platform. **Used as the user** (own login, own groups), **no internet** | **No.** API not enabled |
| Launching pipelines, deploys | CI only (`sa-ci-<tenant>`; people hold no create or `actAs`) | CI and schedules only, protected environment with approval |
| Data access for workloads | `sa-run-<tenant>` in the `-SVC` data groups | `sa-prod-run-<tenant>` in the **prod** `-SVC` data groups |
| Models, endpoints | Registry plus optional test endpoint | Promoted by `sa-promote`; private endpoint or batch; callers in `-INVOKERS` |
| Cross-environment | none | TQA never pushes. Prod pulls approved releases |

## Identities

| Identity | Env | Gets its access from |
|---|---|---|
| Person | TQA | `GCP-ML-TQA-<TENANT>-DS` + `GCP-DATA-*-PII-READ` |
| `sa-run-<tenant>` | TQA | `GCP-DATA-*-PII-READ-SVC` (data); wiring (own bucket and datasets) |
| `sa-ci-<tenant>` | TQA | Wiring: WIF + actAs on own SAs + `aiplatform.user` on own project. No data |
| `sa-serve-<tenant>` | TQA / Prod | Wiring: read own model bucket. No data |
| `sa-nb-<person>` | TQA | VM identity only (logs, package repo). **No data**. The person signs in and queries as themselves |
| `sa-promote` | Prod | Wiring: read the TQA release repo, write the Prod registry |
| `sa-prod-run-<tenant>` | Prod | Prod `GCP-DATA-*-PII-READ-SVC` groups |
| App invoker SA | Prod | `GCP-ML-PROD-<TENANT>-INVOKERS` |
| Platform Terraform SA | both | Builds resources. **Denied every `setIamPolicy`** |

## Principles
1. **Group membership is the only grant.** Removing a person or SA from a group is the revocation. Each group is bound once; nobody grants to an individual.
2. People never hold `aiplatform.user`, `actAs`, `tokenCreator` or `storage.*`.
3. Every state change (run, deploy, promote) is done by an SA launched from CI after the right gate.
4. **Derived data must carry the source tags** (feature tables, results). Otherwise removing someone from a group does not cover the copy (revocation test R4).
5. Workbench is used as the user, so a person's notebook access ends when they leave the groups. The VM SA has no data access; the instance has no outside network.
6. Production has no human path. Audit logs are the evidence.
