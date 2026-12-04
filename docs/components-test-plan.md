# Test plan: Feature Store, Model Registry, Model Endpoints, Workbench notebooks, Experiments

> **Access model: group membership.** In the corporate design every person and service account gets access only as a member of a group bound once to its role or policy tag; removing the member is the revocation. This sandbox cannot create AD groups, so **direct bindings stand in for group membership** (same IAM effect, without the AD sync delay). Design: `docs/architecture/secure-ml-platform-design.md`. Diagrams: `docs/permissions-diagram.md`, `docs/end_to_end/`.

Same principle as the pipelines: **identity + policy tags + no human launches or deploys**. Everything a human can do is view. Everything that changes state is done by a runtime SA launched from CI. Diagrams: `docs/end_to_end/<component>/permissions-diagram.{md,txt}`.

## Where does the Feature Store live?
**Split it in two. The data stays with the EDW, the Vertex AI metadata sits in the AML project.**

| Part | Lives in | Why |
|---|---|---|
| **Offline store = BigQuery feature tables** (`feat_aml.customer_features`) | **EDW project** | A feature is derived from tagged EDW columns, so it must carry the same policy tags (taxonomies live there, data owners govern it). Tags decide who reads which feature column. A copy in the AML project would sit outside data-owner governance |
| **Feature Group and Features** (Vertex AI metadata, point to the BigQuery table) | **AML project** | They are Vertex AI resources. The EDW project has no Vertex AI API and should stay that way |
| **Writer** (`sa-feat`) | AML project SA | Reads EDW source tables (tags it needs), writes only `feat_aml` |

Rules: create the feature table with its tags **first**, then `INSERT … SELECT` (a CTAS output has no tags). Region must match (`us-central1`). Feature Store adds **no access control of its own** for offline reads: BigQuery decides. Vertex AI IAM only guards the metadata (who can create or delete a Feature Group). Offline only, no Feature View or online store.

## What to implement

| Phase | Component | Build (Terraform / scripts) | New identities |
|---|---|---|---|
| 0 | Baseline | `infra/network.tf` (VPC, subnet, Private Google Access) for Workbench; add `notebooks` API; switch `enable_costly` (endpoints, instances) default off | |
| 1 | Feature Store | Dataset `feat_aml` + table with tagged columns; Feature Group + Features; feature pipeline | `sa-feat` |
| 2 | Model Registry | Training pipeline (tiny sklearn on mock data) saves model to `pl-dsN`, uploads a versioned Model with label `data_tags`; promotion job | `sa-promote` |
| 3 | Model Endpoints | Deploy by CI as `sa-serve-dsN`; custom invoker role; undeploy after test (cost) | `sa-serve-dsN`, role `tngEndpointInvoker` |
| 4 | Notebooks | Workbench instance per person (single user), created by automation. **Used as the user**: own login inside the notebook, the VM SA has no data access. **No outside network**: private subnet, no external IP, no NAT, Google APIs only | `sa-nb-dsN` (VM identity only) |
| 5 | Experiments | Pipeline logs params and metrics to experiment `exp-dsN`; derived-value leak check | none |
| 6 | Report | Findings in `docs/policy-report.md`, colleague cases, update diagrams | |

All tests run the same way as before: stand-in SAs and impersonation for me, real users for the colleague. Cost: one n1-standard-2 endpoint node and a small Workbench VM for a few hours (a few dollars). Both are deployed, tested, then removed or stopped.

## Cross-cutting findings to test
1. **Visibility is project-wide** (runs, experiments, models, feature groups): `aiplatform.viewer` shows everyone's. Only separate projects hide it.
2. **A model or feature is derived data.** Access to the model or its predictions can leak what the tags protected. Test a rule: label every Model with its source tags (`data_tags=client,deposits`) and let a caller invoke or promote it only if the caller holds all those tags (CI check).
3. **Service agents are confused deputies.** The Vertex AI service agent reads artifacts at deploy time. If it can read every bucket, ds2 can register a model pointing at ds1's artifact URI. Test it (MR5).
4. **Instances and endpoints run as an SA.** The Workbench VM and the deployed model run as an SA (default Compute SA = Editor if unset). Any person who can use the instance or call the endpoint gets what that SA can reach.
5. `aiplatform.user` bundles launch, upload, promote and deploy. Test a custom role that splits them (MR4).

## Items to verify (not assumed)
- Whether endpoint, model and Feature Group IAM can be scoped per resource (expected: project-level only; test IAM conditions on `resource.name`).
- Exact permissions behind each action: `gcloud iam roles describe roles/aiplatform.user`.
- Workbench credential mode: instance SA identity vs end-user credentials.
- Whether the service agent needs bucket read for deploy (MR5), and whether Feature Group creation needs BigQuery access for the creator.

## Deliverables
Terraform per phase (`infra/feature_store.tf`, `models.tf`, `notebooks.tf`, `network.tf`), scripts in `tests/components/`, results in `docs/policy-report.md`, cases for the colleague.
