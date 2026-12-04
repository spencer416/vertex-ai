# Live demo plan: three data scientist use cases, end to end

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
| 1 | **Notebook** `wb-dsN` | person, runs as `sa-nb-dsN` | Explores allowed data; denied on tags it lacks; cannot launch or list buckets |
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
| 0 Base | `network.tf` (VPC, subnet, Private Google Access, Cloud NAT for pip), APIs (`notebooks`, `compute`), `sa-feat`, `sa-ci-launch`, `sa-promote`, `sa-nb-dsN`, `sa-serve-dsN`, custom roles (`tngEndpointInvoker`) | `terraform plan` clean; all new SAs have only their listed roles |
| 1 Mock data | Extend the mock tables with the label and extra columns per use case (generated in BigQuery) | Row counts and tags unchanged |
| 2 Features | `feat_aml` dataset; per-use-case tagged feature tables; Feature Groups; feature pipeline | FS1 to FS4: tags persist, per-person reads match matrix |
| 3 Training | KFP pipelines per use case: read features, train, log experiment, upload model with `data_tags` | EX1, MR1; cross-checks: ds2 cannot build UC1 |
| 4 Endpoints | CI stand-in deploys, invoker calls predict, then undeploy | EP1 to EP6, EP-P-style denial for non-invokers |
| 5 Notebooks | One Workbench instance per person (start with ds1), created by Terraform as `sa-nb-dsN`; notebooks `uc1.ipynb` etc. | NB1 to NB7, NB11; identity shown inside the notebook |
| 6 Leak tests | Derived-value metric leak (EX5), project-wide visibility (MR3, EP10), service-agent confused deputy (MR5), default-SA instance (NB9) | Findings recorded |
| 7 Prod (optional) | `tng-edw-prod`, `tng-aml-prod`: pull-based promotion, batch scoring, zero human roles | MR-P1 to P3, EP-P1 to P2, FS-P1 to P3 |
| 8 Report | Update `docs/policy-report.md`, diagrams, colleague plan | Evidence per row |

Deliverables: `infra/*.tf` for each phase, `demo/` (pipelines, notebooks, CI stand-in script), `tests/components/`, results in `docs/`.

## Cost and time
Pipeline runs are cents. Endpoints: one n1-standard-2 node each, deployed only while testing (about $0.10 per hour each). Workbench: e2-standard-2 per person, idle shutdown on. Cloud NAT is a small hourly fee. Expect **under $15** for a full day, and nothing running afterwards because endpoints are undeployed and instances stopped.

## Risks and unknowns (plan for them)
- **Driving a notebook without a person.** The stand-in SAs cannot open the Workbench UI. I would run the notebook headless on the instance (IAP SSH and `nbconvert`) so it executes as `sa-nb-dsN`. If IAP or OS Login blocks that, your colleague opens it in the browser and I give the notebook.
- **Feature Group Terraform and API are newer**: if a resource type is missing, I use the API.
- **Quotas** for custom prediction CPUs and Workbench in `us-central1`: check before building.
- **Unverified** (will be tested): per-resource IAM on endpoints, service-agent bucket access, Workbench credential mode.
- **Harness grants**: `sa-ci-launch` and `tokenCreator` for the admin exist only for the demo and are removed after.

## Decisions needed
1. Approve the three use cases, or change them.
2. Include the Prod promotion phase (creates two more projects)?
3. Notebooks: one instance (ds1) or three? Headless run by me, browser by your colleague, or both?
4. Keep endpoints and instances running afterwards, or tear them down? (Default: tear down.)
