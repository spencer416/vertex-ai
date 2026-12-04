# Vertex AI pipeline test plan (for the colleague, real users)

**Goal:** show that a user mapped to `ds1`/`ds2`/`ds3` can trigger a pipeline **only from outside** (CI/portal), see its **results** but never bucket data, and never reach another person's data.
**Already built** (sandbox org `bankingmobile.ca`, folder `MLOps Test` = `838575725788`, region `us-central1`, mock data): Terraform in `infra/`, evidence in `docs/policy-report.md`. You have folder-level rights, so you can also apply the guardrails in `infra/folder-policies/`.

## 1. What exists

| Item | Value |
|---|---|
| Projects | EDW `tng-edw-tqa-mlt` (BigQuery + policy tags), AML `tng-aml-tqa-mlt` (Vertex AI) |
| Runtime SAs | `sa-ds1`, `sa-ds2`, `sa-ds3` @ `tng-aml-tqa-mlt.iam.gserviceaccount.com` |
| Buckets | `tng-aml-tqa-mlt-pl-ds1/2/3` (pipeline root; owner SA only) |
| Result datasets | `res_ds1/2/3` in AML project (runtime SA writes, mapped user reads) |
| Mock tables | `dom_client.client_profile`, `dom_deposits.account_balance`, `dom_payments.payment_txn` (200 rows) |
| Tagged columns | client: `full_name`, `tenure_years`. deposits: `account_id`, `cash_bal`. payments: `payer_acct`, `amount` |

**Tag matrix (direct `categoryFineGrainedReader` on the tag, no groups)**

| Tag | ds1 | ds2 | ds3 |
|---|---|---|---|
| client PII | ✔ | ✘ | ✘ |
| deposits PII | ✔ | ✔ | ✘ |
| payments PII | ✔ | ✘ | ✔ |

## 2. Recommended permissions (the answer to "what do we set on whom")

### Real user mapped to dsN: view only
| Scope | Role | Why |
|---|---|---|
| AML project | `roles/aiplatform.viewer` | See run status, graph, metrics |
| AML project | `roles/logging.viewer` | See run logs |
| AML project | `roles/bigquery.jobUser` | Run own queries |
| EDW datasets (3) | `roles/bigquery.dataViewer` | Table read; tags decide columns |
| Policy tags of their dsN | `roles/datacatalog.categoryFineGrainedReader` | Column access as themselves |
| Dataset `res_dsN` | `roles/bigquery.dataViewer` | Receive results |
| **Never** | `aiplatform.user`, `serviceAccountUser`, `serviceAccountTokenCreator`, any `storage.*`, `owner`, `editor`, `viewer` basic roles | `owner` and `editor` **include `iam.serviceAccounts.actAs`** (tested). `aiplatform.user` allows launching |

### Runtime SA `sa-dsN`
| Scope | Role |
|---|---|
| AML project | `roles/aiplatform.user` (pipelines create child jobs), `roles/bigquery.jobUser` |
| EDW datasets (3) | `roles/bigquery.dataViewer` |
| Own policy tags | `roles/datacatalog.categoryFineGrainedReader` |
| Own bucket only | `roles/storage.objectAdmin` |
| Dataset `res_dsN` | `roles/bigquery.dataEditor` |
| Itself | `roles/iam.serviceAccountUser`: **to verify (test L3).** In our sandbox `sa-ds1` did *not* hold `actAs` on itself, so a launch that passes `service_account=sa-ds1` with its own token may fail |

### Launcher (your GitHub Actions + WIF, corporate side)
| Item | Setting |
|---|---|
| Pool condition | `assertion.repository=='<org>/<repo>' && assertion.ref=='refs/heads/main'` |
| Per actor | `roles/iam.workloadIdentityUser` on `sa-dsN` to `principalSet://iam.googleapis.com/projects/<NUM>/locations/global/workloadIdentityPools/<pool>/attribute.actor/<gh-user>`. One actor maps to one `sa-dsN` |
| Alternative | Launcher SA with `aiplatform.user` + `serviceAccountUser` on the `sa-dsN` it may launch |
| Code | Protected `main`, CODEOWNERS on workflows and pipeline code, pin images by digest, no free-form code or SQL as parameters |

### Admins and defaults
| Principal | Setting |
|---|---|
| Any human | **No** `tokenCreator` on any SA (tested: it is full access to that SA). Owner only for break-glass |
| Default Compute SA | Remove `roles/editor`, or disable (org policy `iam.automaticIamGrantsForDefaultServiceAccounts`) |
| Vertex AI service agents | No data roles |
| Folder admins | Can grant themselves anything: keep the list short and audited |

## 3. Evidence already collected (why those rules)

| Test | Result |
|---|---|
| bob mints a token for `sa-ds1`, no grant | Denied |
| bob given `tokenCreator` on `sa-ds1` | **Bypass:** reads client `full_name` he is not entitled to, lists `pl-ds1` |
| bob given `actAs` on `sa-ds1` only | **Bypass:** launches a pipeline as `sa-ds1` that reads all three domains |
| Revoke the grant | Denied again, but **not for several minutes** (still allowed 2.5 min after revoke) |
| `roles/editor` and `roles/owner` permissions | Both include `iam.serviceAccounts.actAs` |
| Launch with no `service_account` | Denied (needs `actAs` on the default Compute SA) |
| Run metadata visibility | Any `aiplatform.user` user lists everyone's runs. `aiplatform.viewer` is also project-wide |

## 4. Steps for you

1. **Add the real users.** Edit nothing, pass a variable (`email => ds1|ds2|ds3`):
   `cd infra && terraform apply -var billing_account=00D44D-AF83FB-64DD98 -var 'real_users={"a@bankingmobile.ca"="ds1","b@bankingmobile.ca"="ds2"}'`
   (The state is local to the first tester's laptop. Either get the `infra/` folder with `terraform.tfstate` from them, or `terraform import` as needed, or ask them to run this step.)
2. **Apply the guardrails** (optional but this is the point of folder rights): `infra/folder-policies/` (org policies + 3 deny policies). Pass `humans` as **one group** and `break_glass` as your admin. The deny-policy permission names are a draft. Record any that the API rejects.
3. **Connect your launcher** (GitHub Actions + WIF) per section 2. Launch with `service_account=sa-dsN`.
4. Run the tests below as the real users (browser login or `gcloud auth login`, no impersonation).

## 5. Test cases (real user = U, mapped to ds1 unless stated)

| ID | Test | Expected |
|---|---|---|
| L1 | U runs `gcloud ai custom-jobs create` / SDK pipeline submit with `service_account=sa-ds1` | Denied (no create permission) |
| L2 | U submits with no `service_account` | Denied |
| L3 | CI launches a pipeline as `sa-ds1` for U's GitHub actor | Succeeds. If it fails with an `actAs` error, grant `serviceAccountUser` on `sa-ds1` to itself and record it |
| L4 | Another actor tries to launch as `sa-ds1` | Denied by WIF binding |
| L5 | Run from a non-`main` branch or fork | Denied by pool condition |
| T1 | U (ds2 user) queries `SELECT full_name FROM dom_client.client_profile` | Denied; `SELECT segment_cd` works |
| T2 | ds1 user queries all 6 tagged columns | All allowed. ds2 user: deposits only. ds3 user: payments only |
| P1 | Pipeline runs as `sa-ds1`, `sa-ds2`, `sa-ds3` | Each reads only its own tags (matrix above) |
| R1 | U opens the run in the Console | Sees status, graph, metrics, logs |
| R2 | U opens the pipeline bucket or "view output artifact" | Denied, no content |
| R3 | U reads `res_dsN` | Allowed. Reads `res_dsM` of another person: denied |
| R4 | U lists all runs | Sees other people's runs (known finding). Check no sensitive parameter appears in them |
| K1 | U tries `gcloud auth print-access-token --impersonate-service-account=sa-ds1@...` | Denied. After deny policy: still denied for Owner |
| K2 | Admin grants U `tokenCreator` on `sa-ds1` | With deny policy: still denied. Without: bypass, then revoke |
| D1 | (After guardrails) Owner reads a bucket | Denied by deny policy. Break-glass user: allowed and logged |
| D2 | New bucket created in the folder | Uniform access and public-access prevention enforced |
| D3 | Create a service-account key | Denied by org policy |
| D4 | New default Compute SA | No Editor grant |
| A1 | Audit: BigQuery reads, `CreatePipelineJob`, denied attempts | Each attributable: run labels carry the requester |
| V1 | Remove a user from a tag, then re-test | Revocation can take **several minutes**: record the time |

## 6. Report back
Fill PASS/FAIL, and list every deny-policy permission the API rejected, every `actAs` surprise, and the propagation times. Copy findings into `docs/policy-report.md`.

## 7. Notes
- Keep the sandbox. Nothing is deleted. `terraform destroy` removes it all when finished.
- Test-harness switches (default **off**): `harness_impersonation` (admin can impersonate stand-in people and runtime SAs) and `persons_can_launch`. Turn them on only to re-run `tests/run_all.sh`.
- `tests/pipeline/probe.py` and `tests/tokencreator.sh` are the scripts used to produce section 3 evidence.
