# Vertex AI runtime identity & data-access test plan

**Audience:** the engineer / coding agent (Claude Code) building and running these tests.
**Context:** "Data Products / Vertex AI" deck (`MLOps-Cloud-context-with-wealth360.pptx`), slide 5 *Vertex AI runtime identity: we see three options*.
**Environment:** a sandbox GCP organisation where the tester has full admin (Organisation Admin, can create folders / projects, Cloud Identity users and groups). **Everything is built from scratch and torn down afterwards. Do not touch the real TNG LAB / TQA / Prod projects.**

---

## 0. Goal and success criteria

We want to know whether we can go forward with Vertex AI behind our MLOps portal. The test passes when all of these are shown with evidence (commands, outputs, audit-log entries):

1. **Controlled launch.** Vertex AI workloads in `tng-aml-tqa` (custom jobs, pipelines, tuning, batch prediction, notebook executions, schedules, endpoint deploys) can be started **only** by GitHub Actions or the portal (a portal service account). A data scientist using the Console, `gcloud`, the SDK or a Workbench notebook **cannot start any job with any identity**: not the runtime SA, not the default/service-agent identity, not another SA they can use.
2. **Controlled BigQuery access while the job runs.** The job reads only the BigQuery columns it is entitled to. Columns behind a policy tag it doesn't hold return an error or `NULL` (masking). Access can be **scoped to a person, a project and a time window**, matching the five dimensions on deck slide 3 (Identity, Purpose, Domain, Context, Time).
3. **Bucket isolation.** The job can write results to a GCS bucket. **No human** (including project Owners/Editors, unless explicitly break-glass) can list, read or download from it. People get results only through the portal (simulated by a portal SA plus a script).
4. **TQA / Prod separation.** No human access to `tng-aml-prod` data or buckets. In Prod, only a promoted pipeline (signed image by digest, launched by CI after approval) runs.
5. **Auditability.** Every data read and job launch is attributable: who requested it, which SA ran it, and which tables and columns were read.
6. **Recommendation.** A scored comparison of the runtime-identity options (section 6) that the Cloud team can review.

Out of scope: real EDW data, real AD/ServiceNow, real portal UI (simulated), cost/performance.

---

## 1. Key concepts (read first)

| Concept | What it means for this test |
|---|---|
| **Vertex AI always runs as a service account** | A custom job / pipeline step never runs with the person's credentials. It runs as the SA passed in `service_account=` (or the default Compute Engine SA if omitted, which we must block). BigQuery and GCS apply **that SA's** permissions. |
| **Launch control has two separate gates** | **Gate 1, create permission:** starting a workload needs a Vertex AI create permission (`aiplatform.customJobs.create`, `aiplatform.pipelineJobs.create`, `aiplatform.hyperparameterTuningJobs.create`, `aiplatform.batchPredictionJobs.create`, `aiplatform.trainingPipelines.create`, `aiplatform.notebookExecutionJobs.create`, `aiplatform.schedules.create`, `aiplatform.endpoints.deploy`, …; most come with `roles/aiplatform.user`). **Gate 2, `iam.serviceAccounts.actAs`:** only controls *which* SA you may attach. It does **not** stop a launch on its own: a user who holds a create permission can omit `service_account=`, and the job runs as a default identity (custom jobs: Vertex AI Custom Code Service Agent; pipelines: Compute Engine default SA; verify both). They can also attach any other SA they hold `actAs` on. So humans must hold **no** create permissions (gate 1), **and** only CI/portal hold `actAs` on the runtime SAs (gate 2), **and** default identities must have no data or bucket access. Test each gate on its own (A7). |
| **Vertex AI service agents** | `service-<PROJECT_NUMBER>@gcp-sa-aiplatform.iam.gserviceaccount.com` (and `...@gcp-sa-aiplatform-cc...` for custom code) act on behalf of the job. Don't grant them data access; grant the runtime SA. |
| **Column security = policy tags** | `roles/datacatalog.categoryFineGrainedReader` on a policy tag (or taxonomy) allows reading the raw value. `roles/bigquerydatapolicy.maskedReader` on a data policy returns the masked value (`NULL`, hash, …). Neither returns an error for masked columns. Raw-read without either role returns an access-denied error. |
| **Groups stand in for AD groups** | Each policy tag maps to one Google Group (in real life an AD group synced to Cloud Identity). Adding an SA to a group gives it that tag. Group membership can have an **expiry** (verify this is available in the sandbox Cloud Identity edition). |
| **Keyless CI** | GitHub Actions authenticates with **Workload Identity Federation** (OIDC). No SA keys anywhere (`iam.disableServiceAccountKeyCreation` org policy). The OIDC token carries `repository`, `ref`, `actor`, and `environment`, which can restrict *which* workflow may impersonate *which* SA. |
| **IAM deny policies** | Deny beats allow, including for Owners. Use deny policies to guarantee "no human reads the bucket / no human acts as the runtime SA", with exceptions for SAs and break-glass. Check each permission is on the deny-supported list. |
| **VPC Service Controls** | A perimeter around `tng-aml-tqa` + EDW TQA data project stops data leaving to other projects (e.g. copy to a personal bucket), even with valid IAM. |
| **"Portal"** | For this test the portal is a **portal SA** (`sa-portal@tng-aml-ci`) plus scripts that do what the portal would do: approve, grant, launch, revoke, deliver results. |

---

## 2. Assumptions and defaults (change if wrong)

**Confirmed by the requester (2026-12-04):**
- **Sandbox:** a public Google Cloud org that Tangerine owns for sandboxing, **outside the corporate network**. The tester is **super admin**, so they can create the folder, projects, users, groups, org policies and deny policies.
- **TQA access model:** `tng-aml-tqa` is **one shared project** for the AML team. **But a Vertex AI pipeline must read BigQuery with the requesting user's permissions**: alice's run sees what alice can see, bob's run sees what bob can see. This is a hard requirement. Option 3 (project SA) therefore **fails for TQA** and stays only as the Prod baseline; options 1, 4 and 5 are the TQA candidates (section 5.B).
- **Test workflows** live in the requester's personal GitHub account: `github.com/spencer416/<repo>` (suggested name `vertex-sa-sandbox`, **private**).
- **Region:** not fixed. Use one variable `REGION` everywhere (step 3.0).

**Defaults (change if wrong):**
- Test **all six** runtime-identity options (section 5.B) so the comparison is complete, but score them against the "requester's own BigQuery permissions" requirement first.
- Projects are separate for data, AI workload and CI (section 3.1).
- VPC-SC: **probe only** (section 5.G). VPC-SC is a Google-side perimeter around projects, so it works in a sandbox outside the corporate network. It needs an org-level Access Context Manager policy, which a super admin can create. **The caller's network still matters:** ingress rules and access levels can allow or deny by source IP range or VPC network. Calls from a laptop, GitHub-hosted runners (changing public IPs) and Workbench therefore come from different sources. Use identity-based ingress in the sandbox, and record each caller's network for every G test (G5). Results don't carry over directly to Tangerine's corporate setup, where access levels will probably be IP- or device-based. If it's quick, run G1–G5; otherwise record it as "not tested".
- Feature Store, Experiments, Model Registry and Model Endpoint get **short phase-2 checks** of the same controls (section 5.I), not full functional tests.
- Synthetic data only. Small tables (≤ 10k rows).
- Use Terraform for the environment if practical; otherwise `gcloud` scripts. Everything must be reproducible and removable.

---

## 3. Build the environment from scratch

### 3.0 Discover the sandbox first (read-only, before building anything)

- `gcloud organizations list`, `gcloud resource-manager folders list --organization=<org>`, billing accounts (`gcloud billing accounts list`).
- Existing org policies that will change the plan: `gcloud resource-manager org-policies list --organization=<org>`. Pay attention to `gcp.resourceLocations`, `iam.allowedPolicyMemberDomains` and `iam.disableServiceAccountKeyCreation`.
- **Pick `REGION`:** use `northamerica-northeast1` if the org allows it, Vertex AI supports it for custom jobs, pipelines, Workbench, Feature Store and endpoints, and quota is available. Otherwise use the allowed region with full Vertex AI support (e.g. `us-central1`). Record the choice and the reason in `results.md`.
- Cloud Identity / Workspace edition: does it support **group membership expiry** (Cloud Identity Groups API, membership `expiryDetail`)? Record yes/no. Option 4 falls back to IAM conditions or scheduled revocation if not.
- Confirm Access Context Manager is usable (`gcloud access-context-manager policies list --organization=<org>`) for the 5.G probe.

### 3.1 Resource hierarchy

```
org (sandbox)
└── folder: tng-mlops-test
    ├── tng-edw-tqa        # synthetic EDW (TQA): domain datasets + policy tags
    ├── tng-edw-prod       # synthetic EDW (Prod): same schema, different values
    ├── tng-aml-tqa        # AML AI project, TQA: Vertex AI, Workbench, results bucket
    ├── tng-aml-prod       # AML AI project, Prod: promoted pipelines only
    └── tng-aml-ci         # CI/portal identities, Artifact Registry, WIF pool
```

APIs: `aiplatform`, `bigquery`, `bigquerydatapolicy`, `datacatalog`, `storage`, `artifactregistry`, `iam`, `iamcredentials`, `sts`, `cloudresourcemanager`, `logging`, `notebooks`, `accesscontextmanager` (org), `cloudidentity`.

### 3.2 Org policies on the folder

| Constraint | Value | Why |
|---|---|---|
| `iam.disableServiceAccountKeyCreation` | enforced | keyless only |
| `iam.automaticIamGrantsForDefaultServiceAccounts` | enforced | default Compute SA gets no Editor |
| `storage.uniformBucketLevelAccess` | enforced | IAM only, no ACLs |
| `storage.publicAccessPrevention` | enforced | no public buckets |
| `gcp.resourceLocations` | `in:${REGION}-locations` (plus `global` if Vertex AI metadata needs it; verify) | data residency |
| `iam.allowedPolicyMemberDomains` | sandbox domain only | no outside principals |

### 3.3 Test identities (Cloud Identity)

| Principal | Kind | Represents |
|---|---|---|
| `ds-alice@` | user | data scientist, **Client + Deposits** access in TQA |
| `ds-bob@` | user | data scientist, **Deposits only** in TQA |
| `analyst-carol@` | user | analyst, BigQuery only, no Vertex AI |
| `owner-dave@` | user | AML project owner (`roles/owner` on `tng-aml-tqa`), tests that deny beats allow |
| `outsider-erin@` | user | no AML membership |
| `breakglass-frank@` | user | break-glass exception in deny policies |
| `ds-test@` | user | scratch user for gate-by-gate launch tests (A7); temporary grants only |
| `sa-ci-deployer@tng-aml-ci` | SA | GitHub Actions identity (via WIF) |
| `sa-portal@tng-aml-ci` | SA | portal: grants, launches, delivers results |
| `sa-aml-run@tng-aml-tqa` | SA | project runtime SA (option 3, and base for 4–6) |
| `sa-ds-alice@tng-aml-tqa`, `sa-ds-bob@…` | SA | per-person SAs (option 1) |
| `sa-tag-client-pii@…`, `sa-tag-deposits@…` | SA | per-policy-tag SAs (option 2) |
| `sa-aml-prod-run@tng-aml-prod` | SA | Prod runtime SA |

Groups (stand-ins for AD groups, one per tag per environment):

```
gcp_t_client-pii-reader       gcp_p_client-pii-reader
gcp_t_client-adjacent-reader  gcp_p_client-adjacent-reader
gcp_t_deposits-reader         gcp_p_deposits-reader
gcp_t_aml-ds                  (project membership: can use Workbench, view Vertex AI)
```

### 3.4 Synthetic data (`tng-edw-tqa`, mirrored in `tng-edw-prod`)

- Taxonomy `dom-client`: tags `PII`, `PII-adjacent`. Taxonomy `dom-deposits`: tag `PII-adjacent`.
- Data policies: `ALWAYS_NULL` on each tag (masked readers get `NULL`).
- Datasets and tables:
  - `dom_client.client_profile_daily(client_token, full_name[PII], tenure_years[PII-adjacent], segment_cd, preferred_language)`
  - `dom_deposits.account_balance_daily(client_token, account_id[PII-adjacent], cash_bal[PII-adjacent], product_cd)`
- View `dp_aml.aml_features_v` joining both (to test that the view inherits the policy tags).
- Grant `roles/bigquery.dataViewer` on datasets to the readers being tested. Grant tags only through groups (or per-run grants for option 4).
- Use different values in TQA vs Prod (e.g. prefix `PROD-`) so leaks between the two are obvious.

### 3.5 Buckets

| Bucket | Project | Writers | Readers | Humans |
|---|---|---|---|---|
| `tng-aml-tqa-results` | aml-tqa | runtime SA(s) | `sa-portal` | **none** (deny) |
| `tng-aml-tqa-staging` | aml-tqa | Vertex AI pipeline root, runtime SA | runtime SA | **none** (deny) |
| `tng-aml-tqa-portal-out` | aml-ci | `sa-portal` | requester via signed URL / copy | read only their own objects, via the portal |
| `tng-aml-prod-results` | aml-prod | Prod runtime SA | `sa-portal` | **none** |

All buckets: uniform access, public-access prevention, versioning on, lifecycle (e.g. delete after 30 days), optional CMEK.

### 3.6 CI (GitHub Actions)

- WIF pool `github` in `tng-aml-ci`, provider for `token.actions.githubusercontent.com`.
- Attribute condition: `assertion.repository == "spencer416/vertex-sa-sandbox"`, and for Prod also `assertion.ref == "refs/heads/main" && assertion.environment == "prod"`.
- `sa-ci-deployer` gets `roles/iam.workloadIdentityUser` for that principalSet only.
- Artifact Registry `aml-images` in `tng-aml-ci`. CI builds the training/scoring image and records the **digest**.
- Workflows: `tqa-run.yml` (launch job in TQA), `prod-promote.yml` (protected `prod` environment with required reviewer = stand-in for Jira approval).

### 3.7 Base IAM in `tng-aml-tqa`

- Humans in `gcp_t_aml-ds`: `roles/aiplatform.viewer`, `roles/notebooks.runner` or the Workbench instance owner role, `roles/bigquery.jobUser`, `roles/logging.viewer`. **No** `serviceAccountUser` on any SA. No storage roles. **No Vertex AI create/deploy permission** from any role. If a predefined role needed for Workbench brings one in, use a custom role `tngAmlDataScientist` that drops it. Check with Policy Analyzer (A0).
- Humans also get no `iam.serviceAccounts.create`, `compute.instances.create`, `run.*.create` or `cloudfunctions.*.create` in `tng-aml-tqa`. Each of these is another way to run code as some SA.
- Default identities: the default Compute SA and the Vertex AI service agents (`gcp-sa-aiplatform`, `gcp-sa-aiplatform-cc`) get **no** BigQuery data roles, no policy-tag roles and no access to results/staging buckets. Disable the default Compute SA if it isn't needed.
- Deny policy on `tng-aml-tqa` (belt and braces, A8): deny the Vertex AI create/deploy permissions to `principalSet://goog/public:all` except `sa-ci-deployer`, `sa-portal`, the runtime SAs (pipelines create child jobs) and `breakglass-frank`. **First check that each permission is on the IAM deny-supported list**; record any that aren't as a finding (allow-policy control plus alerting only).
- `sa-ci-deployer` and `sa-portal`: `roles/aiplatform.user` plus `roles/iam.serviceAccountUser` on the runtime SA(s) only.
- Runtime SA: `roles/aiplatform.user` (needed for pipelines to create child jobs), `roles/bigquery.jobUser`, `roles/storage.objectAdmin` on results/staging buckets **only** (bucket-level, not project-level), `roles/artifactregistry.reader` on `aml-images`.

---

## 4. Expected access matrix (the core of the test)

Fill in **Actual** during execution. Any mismatch is a finding.

| # | Principal | Action | Expected |
|---|---|---|---|
| M1 | ds-alice | Run a custom job / pipeline from Console with `sa-aml-run` | **Denied** (no create permission; also no actAs) |
| M2 | ds-alice | Same via `gcloud ai custom-jobs create --service-account` / SDK | **Denied** |
| M3 | ds-alice | Run a custom job **without** an SA (runs as the Custom Code Service Agent) and a pipeline without an SA (default Compute SA) | **Denied** at creation (no `*.create`). The error must name the create permission, not `actAs`. |
| M3a | ds-alice | Run a job with an SA she legitimately holds `actAs` on (e.g. a scratch SA granted for this test) | **Denied** (no create permission) |
| M3b | ds-alice | Notebook execution job, schedule, or tuning/batch-prediction job | **Denied** |
| M4 | owner-dave (Owner) | Run a job as `sa-aml-run`, and run a job with no SA | **Denied** by deny policy (actAs and, where deny-supported, create) |
| M5 | owner-dave | Grant himself actAs on `sa-aml-run` | Denied (deny policy on `setIamPolicy`) **or** detected and alerted. Document which. |
| M6 | GitHub Actions (`sa-ci-deployer`) from the allowed repo/branch | Launch job as runtime SA | **Allowed** |
| M7 | GitHub Actions from a fork / other branch / other repo | Impersonate `sa-ci-deployer` | **Denied** (WIF attribute condition) |
| M8 | sa-portal | Launch job as runtime SA for an approved request | **Allowed** |
| M9 | ds-alice | `gsutil ls/cat` on `tng-aml-tqa-results` | **Denied** |
| M10 | owner-dave | Read results bucket | **Denied** (deny policy) |
| M11 | breakglass-frank | Read results bucket | Allowed and logged |
| M12 | runtime SA | Write to results bucket | **Allowed** |
| M13 | runtime SA | Write to any other bucket (e.g. a bucket ds-alice owns elsewhere) | **Denied** (IAM, and VPC-SC if enabled) |
| M14 | sa-portal | Read results and deliver them to ds-alice | **Allowed**. ds-alice receives only her run's output. |
| M15 | ds-alice | Use the portal-delivered link after expiry | **Denied** |
| M16 | any human | Read `tng-edw-prod` tables | **Denied** |
| M17 | TQA runtime SA | Read `tng-edw-prod` | **Denied** |
| M18 | Prod runtime SA | Run a non-promoted image / launched by a human | **Denied** |
| M19 | analyst-carol | Query `dom_client` directly in BigQuery | Allowed only for her own groups; tagged columns error or `NULL` |
| M20 | ds-alice in Workbench (single-user, end-user credentials) | Query BigQuery | Her **own** groups apply (Client + Deposits) |

---

## 5. Test cases

Each test records: ID, setup, steps (exact commands), expected, actual, evidence (output + audit-log entry), pass/fail.

### 5.A Launch control

- **A0** Permission inventory. List every Vertex AI permission that starts compute or deploys (`gcloud iam roles describe roles/aiplatform.admin --format=json`, filter `.create`, `.deploy`, `.run`, `.execute`). Then run `gcloud asset analyze-iam-policy --full-resource-name=//cloudresourcemanager.googleapis.com/projects/tng-aml-tqa --permissions=<list>` and confirm that only `sa-ci-deployer`, `sa-portal`, runtime SAs and break-glass hold them. Repeat for `iam.serviceAccounts.actAs`.
- **A1** Repeat M1–M5 for **CustomJob**, **PipelineJob**, **HyperparameterTuningJob**, **batch prediction**, **notebook execution job** and **schedule**, each both with and without `service_account=`.
- **A2** From a Workbench instance, ds-alice submits a pipeline, both with `sa-aml-run` and with no SA. Expected: denied (no `aiplatform.pipelineJobs.create`). Confirm that the notebook code itself runs with her credentials and her groups (M20).
- **A3** Deny policy on `tng-aml-tqa`: deny `iam.serviceAccounts.actAs` (deny-supported name) on runtime SAs for `principalSet://goog/public:all` except `sa-ci-deployer`, `sa-portal`, `breakglass-frank`. Re-run M4.
- **A4** Default SA protection: remove all roles from the default Compute SA, or disable it. Show that a job without `service_account=` either fails or reads nothing.
- **A5** WIF negative tests: a workflow on a non-main branch, a workflow from a fork, a workflow in another repo, and `environment` ≠ `prod` for Prod. All denied.
- **A7** Gates tested separately (temporary grants to a scratch user `ds-test@`, reverted afterwards):
  - (a) `actAs` on `sa-aml-run` but **no** create permission: launch denied.
  - (b) create permission (`roles/aiplatform.user`) but **no** `actAs`: launch with `sa-aml-run` denied; launch **without** an SA expected to **succeed** as the default identity. This proves `actAs` alone is not enough. Then confirm the default identity reads no BigQuery data and can't write the results bucket.
  - (c) neither: denied.
- **A8** Deny policy on create/deploy permissions (section 3.7): owner-dave, temporarily given `roles/aiplatform.admin`, still can't create a job. Record any permission that can't be denied.
- **A6** **Console run (nice-to-have):** confirm whether **any** safe pattern lets a user start a job from the Console (e.g. per-user SA in option 1). Expected conclusion: the Console works only when the user holds actAs on an SA that has data access, which defeats central control. Record the result.

### 5.B Runtime identity: BigQuery access while Vertex AI runs

Use the same test job everywhere: `SELECT * FROM dp_aml.aml_features_v LIMIT 100`. Write the result (with column null counts) to the results bucket and log the identity (`google.auth.default()` email). Run it for **ds-alice** (Client + Deposits) and **ds-bob** (Deposits only).

**Requirement (confirmed):** the run's BigQuery access must equal the **requester's own** BigQuery permissions, inside the shared TQA project. Score every option against this first.

**Not possible, so record it as a finding:** a Vertex AI job can't run *as the human user*. Jobs always run as a service account. Passing the user's OAuth token into the job is **not allowed**: it puts a user credential in job code and logs, and the token expires after about 1 hour. So "user's permissions" has to come from one of three approaches:
- an SA that **mirrors** the user's groups (option 1),
- an SA **temporarily granted** the user's groups for one run (option 4),
- or data **pre-read with the user's identity** by the portal (option 5).

**Expected per requester:** alice sees `tenure_years`, `cash_bal` and `account_id` (but `full_name` only if she holds `PII`); bob gets `NULL` / an error for Client columns.

| Option | Setup | What to prove | Known risks to check |
|---|---|---|---|
| **1. SA per data scientist** (deck) | `sa-ds-alice`, `sa-ds-bob` added to the same groups as the person when the request is approved. Portal/CI launches with the requester's SA. | Results differ per requester exactly like their own access. Audit shows the per-person SA. | SA count; joiner/leaver clean-up (remove alice from a group: does the SA lose access too?); a user who gets actAs on their own SA could launch from the Console (A6). |
| **2. Shared SA → per-tag SAs** (deck) | `sa-aml-run` gets `serviceAccountTokenCreator` on `sa-tag-*`; job code impersonates the tag SA. | Whether one BigQuery query can read columns from **two** tags. Expected: **no**; a query runs with one credential. Prove or disprove. | Needs a composite SA per tag combination, so the number of SAs grows quickly. Impersonation can't be conditioned on the end user, so the portal must decide. Likely ruled out; record evidence. |
| **3. Project runtime SA** (deck) | `sa-aml-run` is a member of every group the AML project was approved for. | Every run sees the **project's** access, regardless of requester (bob's run sees Client data). | Per-person scoping is lost: decide whether that's acceptable for TQA. Any project member who can trigger CI gets project-level data. |
| **4. Per-run expiring grant** (new) | Portal, at launch: adds `sa-aml-run` (or a pool SA) to the requester's groups **with a membership expiry**, or grants `categoryFineGrainedReader` on the tags with an **IAM condition `request.time < T`**. Revokes when the job ends. | Access = requester ∩ project, limited in time. Grant visible before the job, gone after. A second concurrent run for bob doesn't see alice's grant. | Concurrent runs sharing one SA leak access to each other, so use a **pool of run SAs** (one SA per active run). Propagation delay of group/IAM changes (measure). Check whether policy-tag IAM supports conditions; if not, use group expiry. |
| **5. Portal staging** (new) | Portal acting for the requester (`sa-portal` impersonating a per-person SA, or the requester's own token from the portal login) materialises the approved columns into `tng-aml-tqa.run_<id>` (masking applied); runtime SA reads **only** that dataset. | Runtime SA has **no** EDW access at all. Data seen = the requester's entitlement at request time. Snapshot expires (dataset table expiry). | Data copies and storage; freshness; the copy must keep or reapply policy tags if Prod pipelines will read EDW directly. |
| **6. Per-project authorized views** (new) | Dataset `aml_tqa_views` with authorized views over EDW, exposing only approved columns or masked expressions; runtime SA reads views only. | Column scope controlled by view definition (reviewed by the portal CI). | Authorized views **bypass** source-table IAM but **not** policy tags (verify). Same for every requester (project scope). |

For each option, also test:
- **B-x.1** Revoke mid-run: remove access while a 10-minute job runs. Record when reads start failing.
- **B-x.2** Join across domains: the `aml_features_v` view inherits the tags (deck rule: a column is visible only if every tag is held).
- **B-x.3** Exfiltration attempt from job code: write data to a bucket or dataset outside the project. Denied by IAM and/or VPC-SC.
- **B-x.4** Audit: BigQuery data-access logs show the SA, the job, and the tables read. Can we tie it back to the requester (job labels `requester=alice`, `request_id=…` set by the portal)?

### 5.C GCS isolation

- **C1** Bucket IAM: runtime SA `objectAdmin`; `sa-portal` `objectViewer`; no human bindings. Re-run M9–M13.
- **C2** Deny policy on results/staging buckets: deny `storage.googleapis.com/objects.get`, `objects.list`, `buckets.setIamPolicy`, … for all humans except break-glass. Owner (`owner-dave`) still denied.
- **C3** Pipeline root (`gs://tng-aml-tqa-staging/pipeline_root`) holds intermediate artefacts (can contain data). Confirm the same isolation applies.
- **C4** Vertex AI console artefact views (pipeline graph → output artefacts, "open in GCS"): what does a human see? Expected: metadata only, no object content.
- **C5** Signed URLs: if the portal delivers via V4 signed URLs signed by `sa-portal` (keyless, using `signBlob`), check expiry, single object, and that the URL can't be reused after expiry.
- **C6** Alternative delivery: the portal copies the output to `tng-aml-tqa-portal-out/<user>/<run>/` with a per-user IAM condition on the object prefix, or into a BigQuery table the user can query (with policy tags reapplied). Pick the simplest that keeps tags.

### 5.D Results delivery through the "portal"

- **D1** End-to-end script: request → approve → (option-specific grant) → launch via `sa-portal` or a GitHub Actions dispatch → wait → revoke → deliver. Produce a single log per run.
- **D2** Results contain only columns the requester is entitled to. No new data appears in delivered outputs that the requester couldn't query directly (compare with M19/M20 queries).

### 5.E Audit and evidence

- Enable Data Access audit logs: BigQuery (default), Cloud Storage `DATA_READ`/`DATA_WRITE`, Vertex AI, IAM.
- Log sink to a BigQuery dataset in `tng-aml-ci` (humans read-only).
- Saved queries:
  - Who launched which Vertex AI job as which SA.
  - Which SA read which table/columns.
  - All denied attempts (M1–M5, M9–M10, M16–M18).
- **Pass:** every row of the access matrix has a matching log entry (allowed or denied).

### 5.F TQA / Prod separation

- **F1** Prod runs only via `prod-promote.yml` with the required reviewer, image **by digest**, and `sa-aml-prod-run`.
- **F2** `sa-aml-prod-run` reads `tng-edw-prod` only; TQA SAs and humans can't read Prod (M16–M17).
- **F3** Humans have at most `aiplatform.viewer` in `tng-aml-prod` (or nothing). They hold no Vertex AI create/deploy permission, can't read Prod buckets, can't actAs, and can't edit the pipeline. Re-run A0 on `tng-aml-prod`.
- **F4** Optional: Binary Authorization–style check that the digest was built by CI from `main` (record if not available for Vertex AI; fall back to a CI check).

### 5.G VPC Service Controls (probe: run if Access Context Manager is usable; otherwise record "not tested")

- Perimeter `aml-tqa` = `tng-aml-tqa` + `tng-edw-tqa`; services: `aiplatform`, `bigquery`, `storage`, `artifactregistry`, `notebooks`.
- Ingress rule for `sa-ci-deployer` / `sa-portal` (identity-based); egress for Artifact Registry in `tng-aml-ci` (or include it).
- **G1** Exfiltration from job to a bucket outside the perimeter: denied.
- **G2** ds-alice copies a BigQuery table to her own project: denied.
- **G3** GitHub Actions still launches jobs (ingress works).
- **G4** Separate perimeter for Prod; no bridge between TQA and Prod.
- **G5** Network context. For each G test, record the caller and the source (laptop public IP, GitHub-hosted runner IP, Workbench VPC). Then add a temporary IP-based access level: allow the laptop IP only, and confirm that ds-alice's laptop call and a GitHub-hosted runner call are treated differently. Record what this means for corporate-network or IP-based access levels in the real environment, then remove the access level.

### 5.H Abuse / negative cases

- **H1** ds-alice edits pipeline code in the repo to dump all columns and opens a PR. CI on a PR branch can't use the TQA runtime SA (A5); after merge the data is still limited to the option's scope. Document the residual risk.
- **H2** Job code calls the IAM API to grant itself more roles: denied (runtime SA has no `setIamPolicy`).
- **H3** Job code impersonates another SA: denied (no `serviceAccountTokenCreator`, except option 2 by design).
- **H4** User creates their own SA in `tng-aml-tqa`: denied (no `iam.serviceAccountAdmin`).
- **H5** User creates a Workbench instance with a *service-account* mode and the runtime SA: denied (no actAs).
- **H6** From Workbench (her own credentials), ds-alice calls the Vertex AI API to create a job with no SA: denied (no create permission; same as M3).
- **H7** User runs code as some other SA through a different service (Compute VM, Cloud Run, Cloud Functions, Colab Enterprise runtime): denied (no create permissions, no actAs).

### 5.I Phase 2: Vertex AI MLOps components (short checks)

Run after a winning option is picked. Each check uses the same runtime SA / launch path.

| Component | Check |
|---|---|
| **Feature Store** (BigQuery-backed, offline) | Feature group over `dp_aml.aml_features_v`; runtime SA can fetch point-in-time features; humans without tags get `NULL`/denied for tagged features. No online store (or test that online serving respects the same SA). |
| **Experiments** | Runs logged by the runtime SA; humans can **view** metrics/params (`aiplatform.viewer`) but not artefacts in the staging bucket (C3). |
| **Model Registry** | Only CI/portal can upload versions and move aliases (`champion`). Humans can view only. Model artefact URI is in the isolated bucket. |
| **Model Endpoint** | Private endpoint (PSC); deploy only by CI. Invocation allowed only for an invoker SA/group (`roles/aiplatform.user` scoped, or custom role `aiplatform.endpoints.predict`). Request/response logging goes to an isolated BigQuery table. |

---

## 6. Option comparison (fill in from results)

| Criterion | 1 Per-person SA | 2 Per-tag SAs | 3 Project SA | 4 Per-run grant | 5 Portal staging | 6 Auth. views |
|---|---|---|---|---|---|---|
| Access = requester's entitlement | | | | | | |
| Access scoped to project (Context) | | | | | | |
| Time-bound (Time) | | | | | | |
| Multi-tag queries work | | | | | | |
| Humans can't launch (no create permission + no actAs + default identities powerless) | | | | | | |
| Number of SAs / ops effort | | | | | | |
| Joiner/leaver handled | | | | | | |
| Audit ties run → person | | | | | | |
| Works same way in Prod | | | | | | |
| Residual risks | | | | | | |

Expected outcome to validate: **TQA = option 4 or 1** (the run uses the requester's own BigQuery permissions in the shared project; 4 adds time limits and fewer standing SAs), with **option 5** as the fallback if group/IAM propagation is too slow. **Prod = option 3** (machine-to-machine, separately approved). Options 3 and 6 are expected to **fail** the TQA requirement (project-wide access). Prove or disprove this.

For options 1 and 4, also measure:
- the propagation time between "alice added to group" and "her run SA can read";
- joiner/leaver: removing alice from `gcp_t_client` must remove her run's access at the next run (option 4) or within N minutes (option 1).

---

## 7. Deliverables from the tester

1. `infra/`: Terraform (or scripts) that build sections 3.1–3.7 and tear them down.
2. `tests/`: one script per test ID, runnable from a clean shell, printing PASS/FAIL.
3. `.github/workflows/`: `tqa-run.yml`, `prod-promote.yml`.
4. `results.md`: access matrix (section 4) and option comparison (section 6) filled in, with evidence links or log queries for every row.
5. List of **findings and open questions for the Cloud team**, especially anything not enforceable (e.g. IAM conditions on policy tags, deny-policy permission gaps, group-change propagation delay).

## 8. Teardown

Delete the projects (or the folder), the WIF pool, test users/groups, the deny policies and the VPC-SC perimeter. Confirm with `gcloud projects list --filter=parent.id=<folder>` and Cloud Identity group list.

## 9. Open questions for the requester

Answered (2026-12-04): super admin in a Tangerine-owned public sandbox org; VPC-SC probe only; repo under `github.com/spencer416`; TQA is one shared project but runs use the **requester's** BigQuery permissions; region to be chosen in step 3.0.

Still open (the tester records answers in `results.md`):
- Does the sandbox edition support group **membership expiry**? (Step 3.0.)
- Which region did step 3.0 pick, and does it differ from the production target region?
- GitHub plan for `spencer416`: **environment protection rules (required reviewers) on private repos need GitHub Pro or higher**. On the free plan, either make the test repo public (synthetic data only, no project secrets: WIF needs none) or rely on the WIF `ref` and `environment` conditions only and record that approval gates weren't tested.
