# Secure ML Platform on GCP: Architecture Design

Status: **draft for Security review** · Scope: Vertex AI (Pipelines, Feature Store offline, Experiments, Model Registry, Endpoints), BigQuery with policy tags, Workbench (TQA only).
Evidence: sandbox tests in `docs/end_to_end/*/test-results.md` and `tests/` (IDs such as **EX5** refer to those results).

---

## 1. Decisions on one page

| # | Decision | Why (evidence) |
|---|---|---|
| D1 | **Multi-tenant platform, single-tenant projects.** Shared platform projects (network, CI, registry, logging, keys) serve many tenants. Each **tenant gets its own Vertex AI project**, created by a project factory. | Vertex AI metadata, experiments, models and endpoint IAM are **project-wide** (EX4, EX5, MR3, EP5, EP10). One shared runtime project cannot keep tenants apart. |
| D2 | **Tenant = people with the same data entitlement** (same policy tags, same risk tier), not one model. Use cases of one tenant share its project. A use case that needs different data becomes a new tenant. | Keeps the project count low (the "easy" part of multi-tenancy) without crossing a data boundary. |
| D3 | **One VPC-SC perimeter per environment** (TQA, Prod) around every platform, data and tenant project. **No egress to anything outside the two perimeters.** No bridge between TQA and Prod. The only cross-perimeter path is one read-only promotion pull (R3). | Stops copies to any project or bucket outside the perimeter, including over Google APIs. IAM alone cannot do this (finding NB-N6). |
| D4 | **No internet path.** Shared VPC, private subnets, no external IPs, no Cloud NAT, `restricted.googleapis.com` only, egress firewall deny. Packages come from Artifact Registry remote repos inside the perimeter. | Workloads and notebooks cannot reach outside the perimeter by any route. |
| D5 | **People view; machines change.** People never hold `aiplatform.user`, `actAs`, `tokenCreator` or `storage.*`. Every run, deploy and promotion is done by a tenant SA, launched from CI after review. | tokenCreator or actAs = full bypass (T2, tokencreator tests). |
| D6 | **Data access follows policy tags granted to groups.** Writes go to tagged tables (create, then `INSERT … SELECT`). Derived data inherits source tags. | CTAS drops tags (FS2). Derived metrics leak (EX5). |
| D7 | **Separate duty groups, sourced from Active Directory.** Platform engineering, operations, security, data stewards and tenants are different AD groups synced to Cloud Identity. Data-access groups (per tag, steward-approved) are separate from tenant groups. Service accounts get grants directly through Terraform, never through AD. | Colleague's review; regulated bank. |
| D8 | **Production has no human path.** No notebooks, no console data access. CI pulls only approved releases. | Least privilege; audit. |
| D9 | **Every finding has a guardrail**: org policy, IAM deny, VPC-SC or a CI check (section 10). | Defence in depth. |

---

## 2. What we are protecting against

| Threat | Example | Primary control | Backup control |
|---|---|---|---|
| T1 Data leaves the company | Copy a table to a personal project, `gsutil cp` to an outside bucket, `curl` to the internet | **VPC-SC perimeter** (no egress) | No internet route, org policies, Data Access audit logs |
| T2 Tenant A reads tenant B's data | ds2 reads client PII owned by ds1's use case | Policy tags + separate tenant projects | Audit logs, CI lineage check |
| T3 Leak through derived data | Metric, feature or model built from a tagged column becomes visible to others | Tenant project isolation (EX5) | CI: logged metrics allow-list, model `data_tags` label |
| T4 Privilege escalation | Person mints a token for a runtime SA, or launches a job as it | No tokenCreator/actAs for people (IAM deny) | Org policy: no SA keys |
| T5 Confused deputy | A tenant SA asks Vertex AI to read another tenant's bucket | **Separate projects** (MR5) | CI check: artifact URI in own bucket |
| T6 Stolen credentials used from outside | Leaked token used from a laptop at home | VPC-SC access levels (corporate devices / IP) | Short-lived WIF tokens only, no keys |
| T7 Insider admin | Platform admin reads data | Admins hold no data roles and no tags | Break-glass with alerting |
| T8 Supply chain | Malicious package or image | Artifact Registry remote repo + scanning, image by digest | Binary Authorization (optional) |

---

## 3. Tenancy options

```mermaid
flowchart TB
  classDef bad fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  classDef ok fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef good fill:#eaf7ee,stroke:#2e8b57,color:#12452a

  subgraph A["Option A: one shared project, all tenants"]
    A1["ml-shared<br/>every pipeline, experiment,<br/>model, endpoint of every tenant"]:::bad
  end
  subgraph B["Option B: one project per model / use case"]
    B1["uc-churn"]:::ok
    B2["uc-deposits"]:::ok
    B3["uc-fraud"]:::ok
    B4["... hundreds of projects"]:::ok
  end
  subgraph C["Option C (recommended): shared platform + one project per tenant"]
    CP["Platform projects<br/>network, CI, registry, logs, keys"]:::good
    C1["tenant-retail-analytics<br/>uc-churn, uc-nba"]:::good
    C2["tenant-deposits<br/>uc-forecast"]:::good
    C3["tenant-fincrime<br/>uc-fraud, uc-aml"]:::good
    CP --- C1
    CP --- C2
    CP --- C3
  end
```

| | A: single project | B: per use case | **C: platform + per tenant** |
|---|---|---|---|
| Experiments, models, endpoints visible to other tenants | **Yes** (EX4, MR3, EP10) | No | No |
| Derived-metric leak across tenants | **Yes** (EX5) | No | No |
| Confused deputy across tenants | **Yes** (MR5) | No | No |
| Endpoint invoker scope | **All endpoints** (EP5) | Own | Own tenant |
| Per-tenant VPC-SC / audit / billing | No | Yes | Yes |
| Number of projects | 1 | Very many | Tens |
| Onboarding a use case | Grant only | New project | Same tenant: config only. New data: new project (factory) |
| Security acceptable | **No** | Yes | **Yes** |
| Operations effort | Low | High | Medium (automated) |

**Recommendation: C.** It is still "multi-tenant" where it is safe: one network, one CI, one registry, one perimeter, one set of policies. It is single-tenant only where GCP's controls stop at the project, which is the Vertex AI runtime.

**When may two use cases share a tenant project?** Only when **all** hold:
1. The same people can see both (same group).
2. The same policy tags (or one is a subset whose owner holds all tags).
3. The same environment and risk tier.

Otherwise create a new tenant project.

---

## 4. Resource hierarchy

```mermaid
flowchart TB
  classDef org fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef fold fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef plat fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef data fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ten fill:#fde8f3,stroke:#b0307a,color:#5a1038

  ORG["Organization<br/>org policies, IAM deny at the top"]:::org
  F["Folder: ML Platform"]:::fold
  FT["Folder: TQA<br/>Perimeter PERIM-TQA"]:::fold
  FP["Folder: Prod<br/>Perimeter PERIM-PROD"]:::fold
  FS["Folder: Shared, outside perimeters<br/>org logging sink, security tooling"]:::fold

  ORG --> F
  F --> FT
  F --> FP
  F --> FS

  FT --> TNET["net-host-tqa<br/>Shared VPC, DNS, firewall"]:::plat
  FT --> TOPS["ops-tqa<br/>Artifact Registry, CI SAs, KMS"]:::plat
  FT --> TEDW["edw-tqa<br/>BigQuery, policy tags, feat_* datasets"]:::data
  FT --> TT1["ml-tqa-tenant-a<br/>Vertex AI, buckets, res dataset"]:::ten
  FT --> TT2["ml-tqa-tenant-b"]:::ten

  FP --> PNET["net-host-prod"]:::plat
  FP --> POPS["ops-prod<br/>release registry, CI deploy SAs, KMS"]:::plat
  FP --> PEDW["edw-prod"]:::data
  FP --> PT1["ml-prod-tenant-a"]:::ten
  FP --> PT2["ml-prod-tenant-b"]:::ten

  FS --> LOG["sec-logging<br/>locked log buckets, SIEM export"]:::plat
```

| Project | Contains | Who can change it |
|---|---|---|
| `net-host-<env>` | Shared VPC, subnets, firewall, Cloud DNS for `restricted.googleapis.com`, PSC endpoints | Network team via Terraform |
| `ops-<env>` | Artifact Registry (remote repos for PyPI and images, release repo), CI service accounts, KMS keys | Platform engineering via Terraform |
| `edw-<env>` | Source datasets, taxonomies and policy tags, feature datasets `feat_<tenant>` | Data engineering via Terraform; tags by data stewards |
| `ml-<env>-<tenant>` | Vertex AI (pipelines, Feature Groups, experiments, registry, endpoints), pipeline buckets, results dataset | **Only** the tenant's CI identity at runtime; structure by the project factory |
| `sec-logging` | Org-level log sink, locked buckets, SIEM export | Security |

The policy taxonomy lives once per environment in `edw-<env>`. Feature tables stay in EDW next to their sources, so tags and lineage stay under data governance. Feature Groups in the tenant project point at them, which was tested cross-project (FS9).

---

## 5. Perimeter design (VPC Service Controls)

```mermaid
flowchart LR
  classDef perim fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef out fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  classDef ci fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66

  subgraph PT["PERIM-TQA (enforced)"]
    direction TB
    T1["net-host-tqa"]:::perim
    T2["ops-tqa"]:::perim
    T3["edw-tqa"]:::perim
    T4["ml-tqa-tenant-*"]:::perim
  end

  subgraph PP["PERIM-PROD (enforced)"]
    direction TB
    P1["net-host-prod"]:::perim
    P2["ops-prod"]:::perim
    P3["edw-prod"]:::perim
    P4["ml-prod-tenant-*"]:::perim
  end

  GH["GitHub Actions<br/>WIF OIDC"]:::ci
  CORP["Corporate users<br/>managed device + corp IP"]:::human
  NET["Internet, personal projects,<br/>any other GCP project"]:::out

  GH -->|"ingress rule: only the tenant CI SAs,<br/>only aiplatform + artifactregistry"| PT
  GH -->|"ingress rule: prod deploy SA,<br/>protected environment only"| PP
  CORP -->|"access level: corp device + IP<br/>console and BigQuery read"| PT
  CORP -.->|"no access level for people"| PP
  T2 -->|"R3 read-only pull: sa-promote runs INSIDE PROD,<br/>reads only the ops-tqa release repo"| P2
  PT -.->|"no egress"| NET
  PP -.->|"no egress"| NET
  PT -.->|"no bridge: TQA never writes to Prod"| PP

  linkStyle 3,5,6,7 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

**Restricted services (both perimeters):** `aiplatform`, `bigquery`, `bigquerystorage`, `bigquerydatatransfer`, `storage`, `artifactregistry`, `datacatalog`, `bigquerydatapolicy`, `notebooks`, `cloudkms`, `logging`, `monitoring`, `pubsub`, `secretmanager`, `dataflow`, `compute`, `iamcredentials`, `sts`. In practice: **all VPC-SC-supported services** (check the current supported-products list), with the VPC accessible services list set to `RESTRICTED-SERVICES`.

**Rules**
| Rule | Direction | From | To | Allowed |
|---|---|---|---|---|
| R1 | Ingress TQA | WIF principal set of the tenant CI repo (via SA `sa-ci-<tenant>`) | `ml-tqa-<tenant>`, `ops-tqa` | `aiplatform` launch methods, `artifactregistry` push |
| R2 | Ingress TQA | Access level `corp-managed` (device policy + corporate egress IP) | TQA projects | Console view, `bigquery` read as the user |
| R3 | Egress PROD + matching ingress TQA | `sa-promote` running on a self-hosted runner in `ops-prod` | `ops-tqa` release repo and release bucket only | `artifactregistry` **read**, `storage` **read**. Data flows TQA → Prod and never leaves the two perimeters |
| R4 | Ingress PROD | `sa-ci-deploy-<tenant>` (GitHub protected environment) | `ml-prod-<tenant>` | `aiplatform` deploy and run |
| R5 | Ingress PROD | Break-glass group with access level `corp-managed` | Prod | Time-boxed, alerted |
| none | **Egress** | any | anything outside the two perimeters | **Nothing.** R3 is the only egress rule, read-only and scoped to one identity and one project |

**Rollout:** first in **dry-run** mode for at least two weeks. Collect violations from the audit log (`protoPayload.metadata.@type="type.googleapis.com/google.cloud.audit.VpcServiceControlAuditMetadata"`), add only justified ingress rules, then enforce. The dry-run test cases are in section 12.

**Known VPC-SC caveats to accept or mitigate**
- The GitHub-hosted runner is outside the perimeter. Rule R1 lets **only** that identity in, and **only** the methods it needs. Stronger: self-hosted runners on GKE or VMs inside `ops-<env>` (no ingress rule needed for API calls).
- The console works through ingress via access levels. Without R2, people cannot even view.
- Vertex AI service agents act inside the perimeter, so they are covered. Cross-tenant deputy risk (MR5) is solved by separate projects, not by the perimeter.
- A perimeter does not separate projects **inside** it from each other. Tenant isolation is IAM plus projects. The perimeter stops data leaving the company.

---

## 6. Network design

```mermaid
flowchart TB
  classDef net fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef bad fill:#ffe9e9,stroke:#d12f2f,color:#6b1111

  subgraph HOST["net-host-env (Shared VPC host)"]
    VPC["VPC ml-env<br/>no default network, no auto subnets"]:::net
    SN1["subnet-ml-tenants<br/>Private Google Access ON"]:::net
    SN2["subnet-psc<br/>Private Service Connect endpoints"]:::net
    DNS["Cloud DNS private zones<br/>*.googleapis.com and *.pkg.dev<br/>CNAME to restricted.googleapis.com"]:::net
    FW["Firewall<br/>egress deny all (priority 65534)<br/>allow 199.36.153.4/30 tcp 443<br/>allow internal only as needed"]:::net
    VIP["restricted.googleapis.com<br/>199.36.153.4/30<br/>(only VPC-SC-supported APIs)"]:::res
  end

  subgraph TEN["ml-env-tenant (service project)"]
    PL["Vertex AI Pipelines / training<br/>PSC interface or peering<br/>no public IP"]:::res
    EP["Private endpoint (PSC)<br/>no public endpoint"]:::res
    WB["Workbench (TQA only)<br/>no external IP"]:::res
  end

  ONP["Corporate network<br/>Interconnect / VPN"]:::net
  INET["Internet"]:::bad

  SN1 --- PL
  SN1 --- WB
  SN2 --- EP
  PL -->|"Google APIs via"| VIP
  WB -->|"Google APIs via"| VIP
  DNS --- VIP
  ONP -->|"apps call private endpoint"| EP
  PL -.->|"no NAT, no route"| INET
  WB -.->|"no NAT, no route"| INET

  linkStyle 7,8 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

| Control | Setting |
|---|---|
| External IPs | Org policy `compute.vmExternalIpAccess` = deny all |
| Internet egress | No Cloud NAT, no default route to the internet gateway, egress firewall deny all |
| Google APIs | Only `restricted.googleapis.com` (DNS override). `private.googleapis.com` is **not** used, because it also serves non-VPC-SC APIs |
| Packages | Artifact Registry **remote repositories** (PyPI, Docker Hub mirror) in `ops-<env>`, plus vulnerability scanning. Pipelines pin images **by digest** and set no `packages_to_install` from PyPI in Prod |
| Serving | Endpoints are **private (PSC)**, reachable only from the corporate network. Public endpoint creation is blocked by CI policy |
| Vertex AI workloads | Run attached to the Shared VPC (PSC interface or peering) so their egress follows the same rules |
| On-prem | Interconnect or VPN to the host VPC. On-prem DNS forwards `*.googleapis.com` to restricted |
| Logs | VPC Flow Logs and firewall logs on, to `sec-logging` |

> Note from the sandbox: our demo pipelines installed packages from PyPI (`packages_to_install`). In the corporate design this **fails by intent**. Build a base image with the pinned packages in `ops-<env>` and pass it by digest.

---

## 7. Identities, groups and separation of duties

```mermaid
flowchart LR
  classDef g fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef r fill:#eaf7ee,stroke:#2e8b57,color:#12452a

  G1["grp-mlp-platform-eng<br/>build the platform"]:::g
  G2["grp-mlp-ops<br/>run and support"]:::g
  G3["grp-mlp-security<br/>policies, perimeter, audit"]:::g
  G4["grp-data-stewards-domain<br/>approve tag access"]:::g
  G5["grp-ml-tenant-X-ds<br/>tenant data scientists"]:::g
  G6["grp-ml-tenant-X-approvers<br/>approve PRs and releases"]:::g
  G7["grp-mlp-breakglass<br/>emergency, 2-person"]:::g

  TF["sa-terraform-env<br/>(only via CI on main)"]:::sa
  CIX["sa-ci-tenant-X<br/>launch, actAs runtime only"]:::sa
  RX["sa-run-tenant-X<br/>runtime: data + bucket"]:::sa
  SX["sa-serve-tenant-X<br/>endpoint identity"]:::sa

  G1 -->|"merge to infra repo"| TF
  TF -->|"creates projects, IAM, network"| R1["All projects"]:::r
  G2 -->|"viewer, logging, monitoring,<br/>restart jobs via runbook CI"| R1
  G3 -->|"securityReviewer, VPC-SC admin,<br/>org policy admin"| R1
  G4 -->|"grant FGR on tags to tenant groups"| TAG["Policy tags"]:::r
  G5 -->|"aiplatform.viewer, BigQuery read as self<br/>(tags via group)"| TX["ml-tqa-tenant-X"]:::r
  G6 -->|"GitHub environment approval"| CIX
  CIX -->|"actAs"| RX
  CIX -->|"actAs"| SX
  RX -->|"FGR via tenant group tags"| TAG
```

| Group / identity | Can | Cannot |
|---|---|---|
| Platform engineering | Change Terraform (PR plus review). Applied by `sa-terraform` | Read data; hold tags; apply from a laptop |
| Operations | View all ML projects, logs, metrics; trigger runbook jobs through CI; open support cases | Read data or tags; change IAM; deploy models |
| Security | Manage org policies, IAM deny, VPC-SC, audit sinks; read audit logs | Read data; change workloads |
| Data stewards | Approve and grant tag access (FGR) to **tenant groups** | Change projects or pipelines |
| Tenant data scientists | View own tenant project; query BigQuery **as themselves** within their tags; TQA Workbench; open PRs | Launch, actAs, tokenCreator, `storage.*`, anything in Prod |
| Tenant approvers | Approve PRs and Prod releases in GitHub | Same limits as data scientists in GCP |
| `sa-ci-<tenant>` | Create pipeline jobs and deploys in its own tenant project; actAs its own runtime and serve SAs | Anything in other tenants; read data |
| `sa-run-<tenant>` | Read its tenant's tags; write own bucket and results; register models in its own project | Other tenants' buckets; other projects' Vertex AI |
| Break-glass | Time-boxed, two-person, alerts to Security | Standing access |

**Group membership is the only grant path to people.** Joiners, movers and leavers change AD group membership, never GCP IAM.

### 7.1 Active Directory groups as the source of truth

```mermaid
flowchart LR
  classDef ad fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef g fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef r fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef x fill:#ffe9e9,stroke:#d12f2f,color:#6b1111

  REQ["Access request tool<br/>(IGA: approval by manager<br/>+ data steward / tenant owner)"]:::ad
  AD["Active Directory<br/>GCP-* groups and members"]:::ad
  SYNC["GCDS or Entra ID provisioning<br/>one-way sync, scheduled"]:::ad
  CI["Cloud Identity groups<br/>same names, read-only in GCP"]:::g
  TF["Terraform (infra repo)<br/>binds groups to roles and tags"]:::sa
  IAM["GCP IAM: projects, datasets,<br/>policy tags, buckets"]:::r
  SAS["Tenant SAs<br/>sa-ci / sa-run / sa-serve"]:::sa
  GCPADM["GCP admins"]:::x

  REQ -->|"add / remove member"| AD
  AD --> SYNC
  SYNC --> CI
  TF -->|"group → role binding (once)"| IAM
  CI -.->|"membership decides who"| IAM
  TF -->|"direct grants, steward-approved PR"| SAS
  SAS --> IAM
  GCPADM -.->|"cannot edit synced groups<br/>(sync overwrites; admin role not granted)"| CI

  linkStyle 7 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

**How AD groups reach GCP**
| Option | How | Fit |
|---|---|---|
| **A. Sync (recommended)** | Google Cloud Directory Sync from on-prem AD, or Microsoft Entra ID provisioning, creates the same groups in Cloud Identity | Works with every product used here: IAM, policy tags, Vertex AI, Workbench, console |
| B. Workforce Identity Federation | No sync; IAM binds `principalSet://iam.googleapis.com/locations/global/workforcePools/<pool>/group/<id>` | Some products and console features do not support workforce identities. **Verify** BigQuery policy tags, Vertex AI and Workbench support before choosing |

**Two kinds of group, two owners**
| AD group | Example | Bound in GCP to | Membership approved by |
|---|---|---|---|
| Data access (per domain and sensitivity) | `GCP-DATA-CLIENT-PII-READ`, `GCP-DATA-DEPOSITS-PII-READ`, `GCP-DATA-PAYMENTS-PII-READ` | `categoryFineGrainedReader` on that policy tag, `dataViewer` on the domain datasets | **Data steward** of the domain |
| Tenant role | `GCP-ML-TQA-RETAIL-DS`, `GCP-ML-TQA-RETAIL-APPROVERS` | `aiplatform.viewer`, `logging.viewer`, `bigquery.jobUser`, `res` dataset read, Workbench, in `ml-tqa-retail` | **Tenant owner** (team lead) |
| Platform duty | `GCP-MLP-PLATFORM-ENG`, `GCP-MLP-OPS`, `GCP-MLP-SECURITY` | Roles in section 7 | Platform / Security leads |
| Break-glass | `GCP-MLP-BREAKGLASS` | Elevated, time-boxed (Privileged Access Manager) | Two approvers; alert to Security |

Why separate data groups from tenant groups: an auditor's question "who can read client PII?" is answered by **one** group, and the data steward approves data access without owning the ML projects.

**Rules**
1. **People get GCP access only through AD groups.** Org policy `iam.allowedPolicyMemberDomains` = corporate customer ID. A CI check on the infra repo rejects any `user:` binding.
2. **Service accounts are not AD members.** Tenant SAs get their tags by **direct grant in Terraform**, through a PR approved by the data steward. Removing a person from an AD group never affects a pipeline (section 7: no cascade between people and SAs).
3. **Tenant integrity check (daily job):** every member of `GCP-ML-<env>-<tenant>-DS` must be in **all** the tenant's data groups. Anyone who is not is reported, because the tenant project would show them derived data they are not entitled to (section 3 rule).
4. **No GCP-side editing of synced groups.** Nobody holds Groups Admin in Cloud Identity except the sync account. Changes happen in AD, with an audit trail in the access request tool.
5. **Prod groups have no data roles.** Prod groups exist only for break-glass and read-only monitoring.
6. **Nested groups:** avoid them for data groups, so one membership equals one approval. If used, the sync must flatten them, and the integrity check covers them.

**Timing (revocation)**
| Event | Takes effect in GCP |
|---|---|
| Leaver disabled in AD | Next sync suspends the Cloud Identity user, so sign-in is blocked. Run leavers on a short sync interval or an event-driven push |
| Removed from a group | Sync interval + IAM propagation. We measured **several minutes** of propagation in the sandbox |
| Urgent revoke | Suspend the user in Cloud Identity directly (break-glass runbook), then fix AD |

**Sandbox note:** the sandbox account cannot create AD or Cloud Identity groups. Policy tags there are granted to individual principals. The group bindings above are a like-for-like swap (`serviceAccount:` or `user:` member → `group:` member) and should be tested by the colleague with real groups (test G1–G4 below).

| ID | Test | Expected |
|---|---|---|
| G1 | Add a user to `GCP-DATA-DEPOSITS-PII-READ` in AD | After sync, the user reads the deposits PII column |
| G2 | Remove the user | After sync + propagation, denied; measure the time |
| G3 | Remove a data scientist from the tenant group while their tenant pipeline runs | Pipeline still succeeds (SA grants are separate) |
| G4 | User in the tenant group but missing one of the tenant's data groups | Daily integrity check reports them |

---

## 8. Data access controls

```mermaid
flowchart LR
  classDef d fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef p fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef x fill:#ffe9e9,stroke:#d12f2f,color:#6b1111

  SRC["edw.dom_client.profile<br/>column tenure tagged client PII"]:::d
  FEAT["edw.feat_tenant_a.uc1_features<br/>created WITH tags, then INSERT SELECT"]:::d
  CTAS["CTAS copy<br/>tags lost"]:::x
  MET["Experiment metric<br/>mean_tenure"]:::x
  MOD["Model version<br/>label data_tags=client,deposits,payments"]:::d

  SRC -->|"sa-feat-tenant-a, FGR client"| FEAT
  SRC -.->|"forbidden by CI lint"| CTAS
  FEAT -->|"sa-run-tenant-a"| MOD
  FEAT -.->|"aggregate of a tagged column<br/>visible to every viewer of the project"| MET

  linkStyle 1,3 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

Rules:
1. **Column access needs all three:** `bigquery.jobUser` (project), `bigquery.dataViewer` (dataset), `categoryFineGrainedReader` (tag). Tags are granted to **groups**.
2. **Feature tables are created with tags** by Terraform and filled with `INSERT … SELECT`. CTAS on tagged sources is blocked by a CI lint (FS1, FS2).
3. **Derived data inherits tags.** Each model version carries a `data_tags` label. Promotion is allowed only if the owning tenant group holds every tag (MR7).
4. **Experiments log metrics only** (accuracy, AUC, loss). No aggregates of tagged columns. CI checks metric names against an allow-list (EX5).
5. **Data Access audit logs** are on for BigQuery, Storage and Vertex AI and exported to `sec-logging` (FS10, MR8).
6. **CMEK** with keys in `ops-<env>`, per tenant key ring. Org policy `gcp.restrictNonCmekServices` for BigQuery, Storage and Vertex AI.
7. Optional: **data masking** policies on tags (hash or nullify) so a tenant can join on a masked key without seeing the raw value.

---

## 9. End-to-end flow (TQA to Prod)

```mermaid
sequenceDiagram
  autonumber
  actor DS as Data scientist (tenant A)
  participant WB as TQA Workbench (no internet)
  participant GH as GitHub (PR, Actions, WIF)
  participant CI as sa-ci-tenant-a
  participant RUN as sa-run-tenant-a
  participant TQA as ml-tqa-tenant-a (Vertex AI)
  participant EDW as edw-tqa (BigQuery + tags)
  participant PRO as sa-promote
  participant PRD as ml-prod-tenant-a

  DS->>WB: sign in as self (corp device, access level)
  WB->>EDW: query as the person (own tags)
  DS->>GH: push branch through the approved private Git path, open PR
  GH->>GH: review + CI checks (lineage, CTAS lint, metric allow-list, image digest)
  GH->>CI: WIF token (repo + branch + environment bound)
  CI->>TQA: create PipelineJob, serviceAccount = sa-run-tenant-a
  TQA->>RUN: run as sa-run-tenant-a
  RUN->>EDW: read features (tags enforced)
  RUN->>TQA: log experiment metrics, register model (data_tags label)
  DS->>TQA: view runs, metrics, models (viewer only)
  GH->>GH: release approval by tenant approvers (+ data steward if tags change)
  GH->>PRO: WIF token, protected environment
  PRO->>PRD: pull approved model + image by digest from the TQA release repo (R3, runs inside Prod)
  Note over PRD: Prod pipelines and endpoints run as prod SAs.<br/>No human access. Audit logs only.
```

---

## 10. Exfiltration paths and controls

| # | Path | Control | Layer | Sandbox evidence |
|---|---|---|---|---|
| X1 | Query tagged column without entitlement | Policy tags | BigQuery | **Tested**: FS3 15/15, FS4x denied, T1 |
| X2 | View over a tagged column | Tags still apply | BigQuery | **Tested**: FS8 |
| X3 | CTAS copy drops tags | CI lint; write only to pre-tagged tables | CI | **Tested**: FS2 (tags lost) |
| X4 | Read another tenant's bucket | Bucket IAM + separate projects | IAM | **Tested**: EX6, MR6, B1–B9 |
| X5 | Mint a token or actAs a runtime SA | No tokenCreator/actAs for people; IAM deny | IAM | **Tested**: T2, tokencreator |
| X6 | See another tenant's experiments, models, endpoints | Separate tenant projects | Project | **Tested (risk)**: EX4, MR3, EP10 visible |
| X7 | Derived metric leak | Separate projects + metric allow-list | Project/CI | **Tested (risk)**: EX5 leak |
| X8 | Confused deputy via Vertex AI service agent | Separate projects; CI check on artifact URI | Project/CI | **Tested (risk)**: MR5 registered |
| X9 | Call another tenant's endpoint | Invoker role per tenant project; private PSC endpoint | Project/Network | **Tested (risk)**: EP5 |
| X10 | Copy data to a project or bucket outside the company | **VPC-SC, no egress** | Perimeter | Design; dry-run test V1–V4 |
| X11 | Download to the internet from a VM or notebook | No NAT, no external IP, egress deny | Network | Design; tests NB-N1..N5 |
| X12 | Use stolen credentials from outside | VPC-SC access levels; no SA keys | Perimeter/Org | Design; test V5 |
| X13 | Download from the console (CSV, notebook file) | Access level on a managed device; Workbench download disabled; DLP and endpoint controls | Device | Design |
| X14 | Public endpoint or public bucket | `storage.publicAccessPrevention`; CI forbids public endpoints | Org/CI | Bucket policy applied in sandbox |
| X15 | Malicious package | Artifact Registry remote repo + scanning; digests | Supply chain | Design |
| X16 | Model memorises PII and returns it | Endpoint only on the corporate network; output review in the release gate | Process | Design |

---

## 11. Guardrails as code

**Org policies (ML Platform folder).** Verify exact constraint names in the corporate org before applying.
| Constraint | Value |
|---|---|
| `iam.disableServiceAccountKeyCreation`, `iam.disableServiceAccountKeyUpload` | enforced |
| `iam.allowedPolicyMemberDomains` | corporate customer ID only |
| `iam.automaticIamGrantsForDefaultServiceAccounts` | enforced (no Editor on the default SAs) |
| `iam.workloadIdentityPoolProviders` | only `token.actions.githubusercontent.com` |
| `compute.vmExternalIpAccess` | deny all |
| `compute.skipDefaultNetworkCreation` | enforced |
| `compute.requireOsLogin`, `compute.disableSerialPortAccess` | enforced |
| `compute.restrictSharedVpcHostProjects` | `net-host-<env>` only |
| `storage.uniformBucketLevelAccess`, `storage.publicAccessPrevention` | enforced |
| `gcp.resourceLocations` | approved regions only (Canada regions for a Canadian bank; check Vertex AI feature availability per region) |
| `gcp.restrictNonCmekServices` | bigquery, storage, aiplatform |
| `ainotebooks.disableRootAccess`, `ainotebooks.disableFileDownloads`, `ainotebooks.restrictPublicIp` | enforced (TQA); Workbench API disabled in Prod |
| `gcp.restrictServiceUsage` | allow-list of APIs |

**IAM deny policies (folder):** deny `iam.serviceAccounts.getAccessToken`, `actAs`, `signBlob`/`signJwt`, `storage.objects.get/list` on `ml-*` buckets, and `aiplatform.*.create` to **all human principals** (`principalSet://goog/cloudIdentityCustomerId/...`) except break-glass. A draft is in `infra/folder-policies/` (permission names to verify).

**CI checks (required on every tenant PR)**
1. No `CREATE TABLE … AS SELECT` from tagged sources.
2. Output tables exist in Terraform with tags; lineage of each output column covers its source tags.
3. Logged metrics on the allow-list.
4. Images by digest from `ops-<env>`; no `packages_to_install`.
5. `serviceAccount` equals the tenant runtime SA; artifact URIs are in the tenant's own bucket (MR5).
6. Endpoints are private (PSC); no public endpoint flag.
7. Model `data_tags` ⊆ the tenant group's tags before promotion (MR7).

**Project factory (Terraform module), per tenant:** project in the right folder → attach to Shared VPC → add to the perimeter → enable the API allow-list → SAs (`ci`, `run`, `serve`) → buckets (CMEK, UBLA, PAP) → `res` dataset → tenant groups and IAM → WIF binding to the tenant repo and environments → budget and alerts. One PR creates a tenant. Leaving is the same PR in reverse.

---

## 12. Verification plan

**Already proven in the sandbox (single perimeter-less TQA, 2 projects):** policy tags per person and per SA, tag-preserving feature tables, cross-project Feature Groups, pipelines launched only by a CI identity, view-only people, bucket isolation, token and actAs bypass, and the project-wide risks that drive D1. Results: `docs/end_to_end/test-results.md`, `docs/policy-report.md`.

| Component | Passed | Real findings (FAIL = control did not hold in one shared project) |
|---|---|---|
| Feature Store | 15/15 | none; CTAS drops tags (FS2, expected) |
| Experiments | 9/9 | EX4 visible project-wide; **EX5 derived-metric leak** (recorded as expected risk) |
| Model Registry | 14/15 | **MR5 confused deputy**: ds2's SA registered a model from ds1's bucket |
| Model Endpoints | 9/10 | **EP5**: an invoker of one endpoint can call every endpoint in the project |

All four components were run twice (2026-12-04) with identical results. These findings are why D1 puts each tenant in its own project.

**Still to prove (needs an org admin or the colleague, VPC-SC is not available to the sandbox account):**
| ID | Test | Expected |
|---|---|---|
| V1 | From inside PERIM-TQA, `bq cp` or `CREATE TABLE` into a project outside the perimeter | Blocked; dry-run log shows a violation |
| V2 | `gsutil cp` from a tenant bucket to an outside bucket | Blocked |
| V3 | Vertex AI job writing to a bucket outside the perimeter | Blocked |
| V4 | Tenant project → Prod project read (no bridge) | Blocked |
| V5 | Valid user token used from a non-corporate IP or device | Blocked by access level |
| V6 | GitHub Actions launches a pipeline through ingress R1 | Allowed; any other method by that identity is blocked |
| V7 | Same GitHub identity reads BigQuery data | Blocked (not in the R1 method list) |
| V8 | VM in the tenant subnet: `curl https://pypi.org`, and `curl https://storage.googleapis.com` to an outside bucket | Both fail (no route; restricted VIP plus perimeter) |
| V9 | `private.googleapis.com` not resolvable or not routed | True |
| V10 | Promotion: `sa-promote` (inside Prod) reads the TQA release repo; any other identity or TQA project from Prod, or any TQA write into Prod | Release read allowed; everything else blocked |
| V11 | Tenant A's CI SA launches in tenant B's project | Denied |
| V12 | Re-run MR5 across two tenant projects | Denied (deputy risk removed) |
| V13 | Re-run EX5, EP5, MR3 across two tenant projects | Not visible, not callable |

---

## 13. What we ask Security to approve

1. Option C tenancy (platform + per-tenant projects) and the "tenant = same data entitlement" rule.
2. Two enforced perimeters (TQA, Prod) with **no egress rules**, and the ingress rules R1–R5.
3. Network baseline: no internet path, `restricted.googleapis.com` only, private PSC endpoints.
4. The group model and separation of duties in section 7: AD groups synced to Cloud Identity as the only path for people, data-access groups owned by data stewards, and break-glass.
5. Org policies, IAM deny policies and the CI checks as mandatory guardrails.
6. The single cross-perimeter rule R3 (read-only release pull into Prod).
7. Known residual risks: console screen copy on a managed device; model memorisation; GitHub-hosted runners outside the perimeter until self-hosted runners exist.
