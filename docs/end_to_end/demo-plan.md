# Live demo plan: three data scientist use cases, end to end

> **Access model: group membership.** In the corporate design every person and service account gets access only as a member of a group bound once to its role or policy tag; removing the member is the revocation. This sandbox cannot create AD groups, so **direct bindings stand in for group membership** (same IAM effect, without the AD sync delay). Design: `docs/architecture/secure-ml-platform-design.md`. Diagrams: `docs/permissions-diagram.md`, `docs/end_to_end/`.

Goal: run real resources, not slides: **notebook, feature store, experiment, model registry, endpoint**, for three people with different tag access, and show permissions holding at every hop. Mock data only, TQA only (Prod promotion is an optional last phase).

## The three use cases

| | Person | Use case | Tags they hold | Features | Model |
|---|---|---|---|---|---|
| UC1 | ds1 (alice) | Client attrition risk | client, deposits, payments | tenure, balance, payment amount, segment | logistic regression, label `churned` (mock) |
| UC2 | ds2 (bob) | Deposit balance outlook | deposits only | balance, product, account age | regression on next-period balance (mock) |
| UC3 | ds3 (alan) | Payment anomaly score | payments only | amount, channel, payer account | isolation forest / threshold |

They are chosen so each person's data access differs: UC1 needs three tags (only ds1 can build it), UC2 and UC3 each need one. Cross-checks: ds2 cannot build UC1, ds3 cannot read UC2 features.

## The path each use case follows (same for all three)

| Step | Component | Who / identity | What you will see |
|---|---|---|---|
| 1 | **Notebook** `wb-dsN` | the **person**, signed in inside the notebook (the VM SA has no data access) | Explores allowed data as themselves; denied on tags they lack; no internet; cannot launch or list buckets |
| 2 | **Feature Store** | `sa-feat` (launched by the CI stand-in) | Tagged feature table `feat_aml.ucN_features`, Feature Group + Features |
| 3 | **Experiments** | training pipeline as `sa-dsN` | Params and metrics logged to `exp-ucN` |
| 4 | **Model Registry** | same pipeline | Version uploaded with label `data_tags` |
| 5 | **Model Endpoint** | CI stand-in deploys as `sa-serve-dsN` | Online prediction from an invoker; denied for others |
| 6 | **Back in the notebook** | person | Reads `res-dsN` and the registered model's results |
| 7 | **Promotion (optional)** | `sa-promote` | Approved version copied to a Prod project, scored in batch, no human access |

"CI stand-in" = a script that acts as GitHub Actions through a dedicated `sa-ci-launch` SA (impersonated by the admin, test harness only), so the person never holds `aiplatform.user` or `actAs`. Your corporate GitHub replaces it later.

## What to build

| Phase | Build | Check at the end |
|---|---|---|
| 0 Base | `network.tf` (private subnet, Private Google Access, **no NAT, no external IPs**, egress deny except Google APIs, Artifact Registry repo for approved packages), APIs (`notebooks`, `compute`), `sa-feat`, `sa-ci-launch`, `sa-promote`, `sa-nb-dsN`, `sa-serve-dsN`, custom roles (`tngEndpointInvoker`) | `terraform plan` clean; all new SAs have only their listed roles |
| 1 Mock data | Extend the mock tables with the label and extra columns per use case (generated in BigQuery) | Row counts and tags unchanged |
| 2 Features | `feat_aml` dataset; per-use-case tagged feature tables; Feature Groups; feature pipeline | FS1 to FS4: tags persist, per-person reads match matrix |
| 3 Training | KFP pipelines per use case: read features, train, log experiment, upload model with `data_tags` | EX1, MR1; cross-checks: ds2 cannot build UC1 |
| 4 Endpoints | CI stand-in deploys, invoker calls predict, then undeploy | EP1 to EP6, EP-P-style denial for non-invokers |
| 5 Notebooks | One Workbench instance per person (start with ds1), created by Terraform. VM SA `sa-nb-dsN` holds **no** data roles. I prove the network isolation from the VM as admin; the as-the-user steps need a **real user** | NB-N1 to N5, NB2, NB4b, NB9, NB12 by me; NB1, NB3, NB4, NB4a, NB5 to NB7, NB11, NB-N6 to N8 by a real user |
| 6 Leak tests | Derived-value metric leak (EX5), project-wide visibility (MR3, EP10), service-agent confused deputy (MR5), default-SA instance (NB9) | Findings recorded |
| 7 Prod (optional) | `tng-edw-prod`, `tng-aml-prod`: pull-based promotion, batch scoring, zero human roles | MR-P1 to P3, EP-P1 to P2, FS-P1 to P3 |
| 8 Report | Update `docs/policy-report.md`, diagrams, colleague plan | Evidence per row |

Deliverables: `infra/*.tf` for each phase, `demo/` (pipelines, notebooks, CI stand-in script), `tests/components/`, results in `docs/`.

## Cost and time
Pipeline runs are cents. Endpoints: one n1-standard-2 node each, deployed only while testing (about $0.10 per hour each). Workbench: e2-standard-2 per person, idle shutdown on. Cloud NAT is a small hourly fee. Expect **under $15** for a full day, and nothing running afterwards because endpoints are undeployed and instances stopped.

## Risks and unknowns (plan for them)
- **Notebooks need a real user.** Stand-in SAs cannot sign in inside Workbench, so the as-the-user tests are run by your colleague or you. I build the instance and prove the network isolation from the VM (egress blocked, Google APIs reachable) with admin SSH over IAP.
- **Feature Group Terraform and API are newer**: if a resource type is missing, I use the API.
- **Quotas** for custom prediction CPUs and Workbench in `us-central1`: check before building.
- **Unverified** (will be tested): per-resource IAM on endpoints, service-agent bucket access, Workbench credential mode.
- **Harness grants**: `sa-ci-launch` and `tokenCreator` for the admin exist only for the demo and are removed after.

## Decisions needed
1. Approve the three use cases, or change them.
2. Include the Prod promotion phase (creates two more projects)?
3. Notebooks: one instance (ds1) or three, and which real users run the as-the-user tests?
4. Keep endpoints and instances running afterwards, or tear them down? (Default: tear down.)
5. With no internet, how does code leave the notebook: a private Git route, or copy through the browser?
