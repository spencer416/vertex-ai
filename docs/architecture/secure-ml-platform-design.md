# Secure ML Platform on GCP: Architecture and Operations

Status: **draft for Security review** · Scope: Vertex AI (Pipelines, Feature Store offline, Experiments, Model Registry, Endpoints), BigQuery with policy tags, Workbench (TQA only), VPC Service Controls, network, operations.
Evidence: sandbox tests (`docs/end_to_end/test-results.md`, `tests/`). IDs such as **R4** or **EX5** refer to those results.

---

## 0. The design on one page

**Core concept: access = group membership.** Every person and every service account gets data and view access **only** as a member of a group. Each group is bound to its role or policy tag **once**. Taking a user or SA out of the group removes the access: after the AD sync (up to about 1 hour) plus IAM propagation (measured **≤ 2 minutes**). Nobody, including Terraform, grants access to an individual.

| # | Decision | Evidence |
|---|---|---|
| D1 | **Access = group membership; removal = revocation.** Data groups per policy tag (people and `-SVC` for SAs) carry FGR + `dataViewer`. Tenant groups carry view roles. | R1, R2, R8, R9 |
| D2 | **Derived data must carry the source tags** (feature and result tables are created with tags, then `INSERT … SELECT`). Then removal covers derived data too. Untagged copies are blocked. | R3 vs R4 |
| D3 | **Multi-tenant platform, one project per tenant.** Tenant = people with the same data entitlement. Vertex AI visibility is project-wide, so the tenant project + tenant group is the boundary. | EX4, EX5, MR3, MR5, EP5 |
| D4 | **One VPC-SC perimeter per environment, no egress.** Nothing leaves the perimeter, even over Google APIs. | design; V1–V13 |
| D5 | **No internet path.** No external IPs, no NAT, `restricted.googleapis.com` only, private endpoints. | NB-N1–N5 (design) |
| D6 | **People view; machines change.** People never hold `aiplatform.user`, `actAs`, `tokenCreator` or `storage.*`; those would bypass group removal. | T2, tokencreator |
| D7 | **Three layers, three owners.** Platform builds resources (cannot set IAM). IAM/Security binds groups once. AD membership grants access. | — |
| D8 | **Production has no human path.** No prod group gives a person data or console access. | — |
| D9 | **Simple to operate:** one-time setup, a short per-tenant runbook, and zero GCP work for joiners and leavers. | section 11 |

---

## 1. Access = group membership

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ad fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  IGA["Access request tool<br/>approvals: manager,<br/>data steward, tenant owner"]:::ad
  P["Person"]:::human
  S["Service account<br/>sa-run-T"]:::sa
  GD["GCP-DATA-DOMAIN-PII-READ"]:::grp
  GDS["GCP-DATA-DOMAIN-PII-READ-SVC"]:::grp
  GT["GCP-ML-ENV-T-DS"]:::grp
  TAG["Policy tag + datasets<br/>(BigQuery)"]:::res
  PRJ["Tenant project<br/>(Vertex AI views)"]:::res

  IGA -->|"add / remove"| GD
  IGA -->|"add / remove"| GDS
  IGA -->|"add / remove"| GT
  P -->|"member"| GD
  P -->|"member"| GT
  S -->|"member"| GDS
  GD -->|"bound ONCE: FGR + dataViewer"| TAG
  GDS -->|"bound ONCE: FGR + dataViewer"| TAG
  GT -->|"bound ONCE: viewer roles"| PRJ
```

**Group catalogue**
| Group | Members | Bound once to | Remove a member → |
|---|---|---|---|
| `GCP-DATA-<DOMAIN>-PII-READ` | people | `categoryFineGrainedReader` on the domain PII tag; `dataViewer` on domain and feature datasets | BigQuery on that domain denied, including tagged derived tables |
| `GCP-DATA-<DOMAIN>-PII-READ-SVC` | tenant SAs | same | Tenant pipelines fail at the first tagged read |
| `GCP-ML-<ENV>-<T>-DS` | tenant data scientists | `aiplatform.viewer`, `logging.viewer`, `bigquery.jobUser`, `dataViewer` on `res_T`, `notebooks.runner` (TQA) | Runs, experiments, models, endpoints and notebook hidden |
| `GCP-ML-<ENV>-<T>-INVOKERS` | application SAs | custom `tngEndpointInvoker` (predict only) | App can no longer call the tenant's endpoints |
| `GCP-ML-<T>-APPROVERS` | approvers | GitHub protected environments | Cannot approve |
| `GCP-MLP-OPS` / `-SECURITY` / `-PLATFORM-ENG` | duty teams | section 9 | Duty removed |
| `GCP-MLP-BREAKGLASS` | none standing | Privileged Access Manager, time-boxed | — |

Why two data groups per tag: people and workloads are approved by different processes and reviewed differently. An auditor's question "who and what can read client PII?" is answered by two groups.

**Wiring (not group-based, set once per tenant, gives no data access):** WIF from the tenant's GitHub repo to `sa-ci-T`; `sa-ci-T` actAs on its own `sa-run-T` and `sa-serve-T`; each tenant SA's write access to its own bucket, `feat_T` and `res_T`; the Vertex AI service agent's metadata read on feature datasets.

### 1.1 How AD groups reach GCP
| | How | Note |
|---|---|---|
| **People (recommended: sync)** | Google Cloud Directory Sync (on-prem AD) or Entra ID provisioning → Cloud Identity groups with the same names | Works with every product used here. Workforce Identity Federation is an alternative, but verify policy-tag, Vertex AI and Workbench support first |
| **Service accounts** | AD cannot hold a Google SA as a user. Two options: (a) an AD **contact object** carrying the SA's e-mail, synced as an external group member; (b) the `-SVC` group lives in Cloud Identity only, managed through the **same access request tool** via its Google connector | **Verify** option (a) with your sync tool. Either way, removal happens in one place, with one approval trail |

Sync interval: configure 15–60 minutes. Leavers are pushed on an event (or a short interval).

---

## 2. Revocation: measured

```mermaid
sequenceDiagram
  autonumber
  participant IGA as Access request tool
  participant AD as Active Directory
  participant CI as Cloud Identity
  participant IAM as GCP IAM
  participant BQ as BigQuery / Vertex AI
  IGA->>AD: remove person or SA from group
  AD->>CI: sync (configured 15–60 min)
  CI->>IAM: membership change
  IAM->>BQ: propagation (measured: tags 89–111 s, datasets 90 s, Vertex AI views 87 s)
  BQ-->>BQ: next query or view: denied
```

**Sandbox results** (`tests/revocation/`; removal of the binding stands in for group removal, so add the sync interval in production):
| ID | After removal | Result | Meaning |
|---|---|---|---|
| R1 | Person queries a tagged column | **Denied after 111 s** (re-run: 89 s) | Membership removal works for people |
| R2 | Pipeline SA queries a tagged column | **Denied** (≤ 111 s) | Works for workloads; pipelines stop at the next read |
| R3 | Tagged **derived** feature table | **Denied** | Derived data created with tags is covered |
| R4 | **Untagged** copy (CTAS) | **Still readable: GAP** | Untagged derived data escapes revocation → block CTAS, require tags (D2) |
| R5a | Results of a query run **before** removal, fetched by job ID | **Still readable: GAP** (twice) | The job owner can re-read their own earlier results (temporary table, about 24 h) |
| R5b | Same query again (cache) | **Denied** | Cache does not bypass |
| R6 | Storage Read API session opened **before** removal | **Still readable: GAP** (200 rows) | An open read session keeps working (sessions last up to 6 h). A **new** session is denied (R6b) |
| R7 | Untagged column after removal from the tag only | Readable | So the data group must also carry `dataViewer` |
| R8 | Whole table after removal from the full data group | **Denied after 90 s** | Data group = FGR + `dataViewer` |
| R9 | Vertex AI experiments after removal from the tenant group | **Denied after 87 s** | Tenant views follow membership |
| R10 | Re-added to the groups | **Allowed within seconds** | Onboarding works the same way |

**What removal does not cover, and the control**
| Gap | Control |
|---|---|
| Untagged copies (R4) | CI blocks CTAS and untagged output tables; daily scan for untagged columns in `feat_*` / `res_*`; tables created by the platform with tags |
| Earlier results and open sessions (R5a, R6) | Accept the short window, or for urgent cases **disable the account** (Cloud Identity suspend for people, `gcloud iam service-accounts disable` for SAs). Keep exports to GCS blocked |
| Data already seen | Managed devices, console download limits, VPC-SC, audit |
| Someone holding `actAs` / `tokenCreator` on an SA in the group | Never granted to people (deny policy); then group removal cannot be bypassed |

---

## 3. Tenancy: one project per tenant

| | One shared project | Project per use case | **Platform + project per tenant** |
|---|---|---|---|
| Other tenants' experiments, models, endpoints visible | **Yes** (EX4, MR3, EP10) | No | No |
| Derived-metric leak (EX5) | **Yes** | No | No |
| Confused deputy via service agent (MR5) | **Yes** | No | No |
| Endpoint invoker scope (EP5) | **All endpoints** | Own | Own tenant |
| Projects to run | 1 | hundreds | tens |
| **Security acceptable** | **No** | Yes | **Yes** |

**Tenant** = a team whose members all hold the same data groups (same tags, same risk tier). Use cases of that team share the tenant project. A use case that needs other data becomes a new tenant. Someone working for two tenants is a member of both tenants' groups; the tenant SAs, not people, carry pipeline data access, so data cannot be mixed through a pipeline.

```mermaid
flowchart TB
  classDef plat fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef ten fill:#fde8f3,stroke:#b0307a,color:#5a1038
  classDef data fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  P1["Platform projects (shared)<br/>network, CI, registry, logs, keys"]:::plat
  E1["EDW (shared)<br/>tables, policy tags, feat_T"]:::data
  T1["ml-tqa-retail<br/>churn, next-best-offer"]:::ten
  T2["ml-tqa-deposits<br/>forecast"]:::ten
  T3["ml-tqa-fincrime<br/>fraud, AML"]:::ten
  P1 --- T1
  P1 --- T2
  P1 --- T3
  E1 --- T1
  E1 --- T2
  E1 --- T3
```

---

## 4. Resource hierarchy

```mermaid
flowchart TB
  classDef org fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef fold fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef plat fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef data fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ten fill:#fde8f3,stroke:#b0307a,color:#5a1038

  ORG["Organization"]:::org
  F["Folder ML Platform<br/>org policies + IAM deny"]:::fold
  FT["Folder TQA<br/>PERIM-TQA"]:::fold
  FP["Folder Prod<br/>PERIM-PROD"]:::fold
  ORG --> F
  F --> FT
  F --> FP
  FT --> TN["net-host-tqa"]:::plat
  FT --> TO["ops-tqa<br/>registry, CI SAs, KMS"]:::plat
  FT --> TE["edw-tqa<br/>tables, policy tags, feat_*"]:::data
  FT --> TT["ml-tqa-T (per tenant)"]:::ten
  FP --> PN["net-host-prod"]:::plat
  FP --> PO["ops-prod<br/>release registry, KMS"]:::plat
  FP --> PE["edw-prod"]:::data
  FP --> PT["ml-prod-T (per tenant)"]:::ten
  ORG --> SL["sec-logging<br/>org sink, locked buckets"]:::plat
```

Policy taxonomies live once per environment in `edw-<env>`; data groups are bound there once per tag. Feature tables stay in EDW next to their sources; Feature Groups in the tenant project point at them (FS9).

---

## 5. Perimeter (VPC Service Controls)

```mermaid
flowchart LR
  classDef perim fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef out fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  classDef ci fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66

  subgraph PT["PERIM-TQA"]
    T1["net-host, ops, edw, ml-tqa-*"]:::perim
  end
  subgraph PP["PERIM-PROD"]
    P1["net-host, ops, edw, ml-prod-*"]:::perim
  end
  GH["GitHub Actions (WIF)"]:::ci
  CORP["Corporate user<br/>managed device + corp IP"]:::human
  NET["Internet, personal projects,<br/>any other GCP project"]:::out

  GH -->|"R1 ingress: tenant CI SAs,<br/>aiplatform + artifactregistry only"| PT
  GH -->|"R4 ingress: prod deploy SA"| PP
  CORP -->|"R2 access level: console view,<br/>BigQuery as the user"| PT
  CORP -.->|"no access level"| PP
  T1 -->|"R3 read-only pull by sa-promote<br/>running inside PROD"| P1
  PT -.->|"no egress"| NET
  PP -.->|"no egress"| NET
  PT -.->|"no bridge: TQA never writes to Prod"| PP

  linkStyle 3,5,6,7 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

| Rule | Direction | From → To | Allowed |
|---|---|---|---|
| R1 | Ingress TQA | tenant CI SAs (WIF) → `ml-tqa-T`, `ops-tqa` | launch methods, registry push |
| R2 | Ingress TQA | access level `corp-managed` → TQA projects | console view; BigQuery as the user |
| R3 | Egress PROD + ingress TQA | `sa-promote` in `ops-prod` → `ops-tqa` release repo | **read only** |
| R4 | Ingress PROD | `sa-ci-deploy-T` (protected environment) → `ml-prod-T` | deploy, run |
| R5 | Ingress PROD | break-glass group + `corp-managed` | time-boxed, alerted |
| — | Egress | anything else | **nothing** |

Restricted services: **all VPC-SC-supported services** (at least `aiplatform`, `bigquery`, `bigquerystorage`, `storage`, `artifactregistry`, `datacatalog`, `bigquerydatapolicy`, `notebooks`, `cloudkms`, `logging`, `iamcredentials`, `sts`). Roll out in **dry-run** for two weeks, then enforce. A perimeter does not separate projects **inside** it; tenant isolation is groups + projects. The perimeter stops data **leaving the company**.

---

## 6. Network

```mermaid
flowchart TB
  classDef net fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef bad fill:#ffe9e9,stroke:#d12f2f,color:#6b1111

  subgraph HOST["net-host-env (Shared VPC)"]
    SN["Private subnets<br/>Private Google Access"]:::net
    DNS["Private DNS: *.googleapis.com,<br/>*.pkg.dev → restricted.googleapis.com"]:::net
    FW["Firewall: deny all egress,<br/>allow 199.36.153.4/30:443"]:::net
    VIP["restricted.googleapis.com<br/>(VPC-SC APIs only)"]:::res
  end
  subgraph TEN["ml-env-T"]
    WL["Pipelines, training,<br/>Workbench (TQA)"]:::res
    EP["Private endpoint (PSC)"]:::res
  end
  ONP["Corporate network<br/>Interconnect / VPN"]:::net
  INET["Internet"]:::bad

  SN --- WL
  WL -->|"Google APIs"| VIP
  DNS --- VIP
  ONP -->|"apps call"| EP
  WL -.->|"no NAT, no external IP"| INET

  linkStyle 4 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

| Control | Setting |
|---|---|
| External IPs | Org policy `compute.vmExternalIpAccess` deny |
| Internet | No Cloud NAT, no default internet route, egress firewall deny |
| Google APIs | `restricted.googleapis.com` only (not `private.googleapis.com`) |
| Packages | Artifact Registry remote repos + scanning; images by digest; no `pip install` from the internet at run time |
| Serving | Private (PSC) endpoints only |
| Logs | VPC Flow Logs, firewall logs → `sec-logging` |

---

## 7. Data controls

```mermaid
flowchart LR
  classDef d fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef x fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000
  G["Data group<br/>(membership = access)"]:::grp
  SRC["Source table<br/>tagged column"]:::d
  FEAT["feat_T / res_T<br/>created WITH the tag"]:::d
  CTAS["CTAS / export<br/>tag lost"]:::x
  MET["Metric of a tagged column"]:::x
  G -->|"FGR + dataViewer"| SRC
  G -->|"same tag: removal covers it (R3)"| FEAT
  SRC -->|"INSERT SELECT"| FEAT
  SRC -.->|"blocked by CI (R4)"| CTAS
  FEAT -.->|"blocked by metric allow-list (EX5)"| MET
  linkStyle 3,4 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

1. A tagged column needs `jobUser` + `dataViewer` + FGR. The data group carries the last two (R7, R8).
2. Output tables are created with the source tags and filled with `INSERT … SELECT`. No CTAS from tagged sources (FS2, R4).
3. A model's `data_tags` label lists its source tags; promotion only if the tenant's `-SVC` groups hold all of them (MR7).
4. Experiments log allow-listed model metrics only (EX5).
5. Data Access audit logs on for BigQuery, Storage, Vertex AI → `sec-logging`. CMEK per tenant.

---

## 8. End-to-end flow

```mermaid
sequenceDiagram
  autonumber
  actor DS as Data scientist (tenant T)
  participant GRP as Groups (AD)
  participant WB as TQA Workbench
  participant GH as GitHub + CI
  participant RUN as sa-run-T
  participant TQA as ml-tqa-T
  participant EDW as edw-tqa
  participant PRD as ml-prod-T
  DS->>GRP: request GCP-ML-TQA-T-DS + data groups (approved)
  DS->>WB: sign in as self
  WB->>EDW: query as the person (data groups)
  DS->>GH: pull request (code only)
  GH->>GH: review + checks (tags, no CTAS, metrics, digest)
  GH->>TQA: sa-ci-T launches pipeline as sa-run-T
  RUN->>EDW: read via -SVC groups, write tagged feat_T / res_T
  RUN->>TQA: experiments, model version (data_tags)
  DS->>TQA: view (tenant group)
  GH->>PRD: approved release pulled by sa-promote; prod runs as sa-prod-run-T
  GRP-->>DS: leaver: removed from groups → access ends after sync
```

---

## 9. Separation of duties

| Team (group) | Does | Cannot |
|---|---|---|
| Platform engineering (`GCP-MLP-PLATFORM-ENG`) | Terraform for **resources** (projects, network, SAs, buckets, tables with tags) through CI | Set any IAM (the platform Terraform SA is **denied `setIamPolicy`**); read data |
| Security / IAM (`GCP-MLP-SECURITY`) | Org policies, deny policies, VPC-SC, **binding groups once**, wiring per tenant, audit | Read data; add members to data groups |
| Operations (`GCP-MLP-OPS`) | Monitor, logs, restart through runbook CI, support | Read data; change IAM; deploy |
| Data stewards | Approve data-group membership (people and `-SVC`) | Change IAM bindings or resources |
| Tenant owner | Approve tenant-group membership | Same as data scientists in GCP |
| Data scientists | View own tenant; query as self within their data groups; PRs | Launch, actAs, tokenCreator, `storage.*`, anything in prod |
| Break-glass | Time-boxed elevation via PAM, two approvers | Standing access |

---

## 10. Exfiltration paths and controls

| # | Path | Control | Evidence |
|---|---|---|---|
| X1 | Query without entitlement | Data groups on tags | FS3, R1, R8 |
| X2 | Keep access after leaving | Removal from groups | R1–R3, R8, R9 |
| X3 | Untagged copy | CI block + daily scan | FS2, R4 |
| X4 | Re-read earlier results / open sessions | Short window; disable account for urgent cases | R5a, R6 |
| X5 | Another tenant's bucket | Bucket wiring + tenant projects | EX6, MR6 |
| X6 | actAs / tokenCreator bypass | Never for people; IAM deny | T2, tokencreator |
| X7 | See other tenants' runs, models | Tenant projects | EX4, MR3, EP10 |
| X8 | Derived metric leak | Tenant projects + metric allow-list | EX5 |
| X9 | Confused deputy | Tenant projects | MR5 |
| X10 | Call another tenant's endpoint | `-INVOKERS` per tenant project | EP5 |
| X11 | Copy outside the company | VPC-SC, no egress | V1–V4 |
| X12 | Internet download / upload | No NAT, no external IP | NB-N1–N5 |
| X13 | Stolen credentials from outside | VPC-SC access levels, no SA keys | V5 |
| X14 | Terraform or an admin grants access quietly | Deny `setIamPolicy` for platform SA; daily drift check for non-group bindings | G6, A4 |

---

## 11. Operations: what the cloud team sets up

Simple by design: **once** for the platform, **one short runbook** per tenant, **nothing in GCP** for people.

```mermaid
flowchart TB
  classDef once fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef ten fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef day fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  A["ONCE: platform setup<br/>folders, org policies, deny policies,<br/>perimeters, network, logging, sync"]:::once
  B["PER TENANT (about 1 day):<br/>1 platform builds resources<br/>2 IAM binds groups + wiring<br/>3 steward adds -SVC members"]:::ten
  C["EVERY DAY: zero GCP work<br/>joiners, movers, leavers = AD membership"]:::day
  D["RECURRING: access reviews,<br/>drift and integrity checks, alerts"]:::day
  A --> B --> C --> D
```

### 11.1 One-time platform setup (checklist)
| # | Step | Owner |
|---|---|---|
| 1 | Folders `ML Platform` / `TQA` / `Prod` | Cloud team |
| 2 | Org policies on `ML Platform` (list in section 12, Guardrails) | Security |
| 3 | IAM deny policies: no `actAs` / `getAccessToken` / `storage.*` for people; no `setIamPolicy` for the platform Terraform SA | Security |
| 4 | Shared VPC per env, subnets, firewall, private DNS for `restricted.googleapis.com`, Interconnect/VPN | Network |
| 5 | `ops-<env>`: Artifact Registry remote repos, KMS, CI identities | Platform |
| 6 | `edw-<env>`: taxonomies and policy tags; **bind data groups once per tag** | Data engineering (tags), Security (bindings) |
| 7 | AD groups created: data groups per tag (people and `-SVC`), duty groups; sync to Cloud Identity at 15–60 min | Identity team |
| 8 | VPC-SC: two perimeters in dry-run → enforce after review | Security |
| 9 | `sec-logging`: org sink, Data Access logs, alerts | Security |
| 10 | GitHub: WIF pool, repo template with required checks | Platform |

### 11.2 Per-tenant runbook
| Step | What | Owner | Tool |
|---|---|---|---|
| 1 | Request: tenant name, owner, data groups needed | Tenant owner | Ticket |
| 2 | Approve data scope | Data stewards | Access request tool |
| 3 | Build `ml-tqa-T` (and later `ml-prod-T`): project, Shared VPC attach, perimeter, APIs, SAs, buckets, `feat_T`, `res_T` with tags | Platform | Terraform (no IAM) |
| 4 | Create AD groups `GCP-ML-<ENV>-T-DS`, `-INVOKERS`, `-APPROVERS`; bind them once; wiring (WIF, actAs, own-resource writes); remove the creator's automatic Owner | Security / IAM | Their tool |
| 5 | Add `sa-run-T` to the needed `-SVC` data groups | Data steward | Access request tool |
| 6 | Smoke test: pipeline runs, a non-member is denied | Platform | CI |

**People (joiner / mover / leaver):** request or remove AD groups in the access request tool. **No GCP change, no ticket to the cloud team.**

### 11.3 Recurring operations
| Cadence | Task | Owner |
|---|---|---|
| Daily | Drift check: any IAM binding to an individual (`user:` / non-wiring `serviceAccount:`) → alert | Automated (A4) |
| Daily | Tenant integrity: every `-DS` member holds all the tenant's data groups | Automated (A4) |
| Daily | Untagged columns in `feat_*` / `res_*` → alert | Automated (A4) |
| Quarterly | Access recertification of all `GCP-*` groups | Group owners |
| On alert | Revocation-sensitive leaver: suspend account / disable SA | Security (runbook) |
| On change | Perimeter dry-run violations reviewed before any rule change | Security |

---

## 12. Automation: what to automate and how secure it is

Principle: **automation builds and checks; it does not grant.** The only things that change access are group memberships, approved by people in the access request tool.

| ID | Automation | Identity and rights | Why it is safe | Residual risk / control |
|---|---|---|---|---|
| A1 | **Resource build** (Terraform per tenant) | `sa-tf-platform`, run only from CI on `main` after review; WIF, no keys; create resources in the ML folder | **Denied every `setIamPolicy`, `actAs`, `getAccessToken`, data read** (IAM deny) | A wrong resource; caught by review and A4 |
| A2 | **Group binding and wiring** (optional; small scale can stay manual) | Separate repo **owned by Security**, separate SA `sa-iam-wiring` with `setIamPolicy` on the ML folder only; two-person review | Only binds **groups**, never individuals (CI lint rejects `user:` and unknown `serviceAccount:` members); every change reviewed and logged | Compromise of that SA; protect with branch protection, WIF on a protected environment, alert on every `SetIamPolicy` |
| A3 | **Membership** | Access request tool (IGA) → AD → sync | Approvals, expiry dates, recertification are built in | Sync failure delays removal; alert if sync is late; suspend account for urgent cases |
| A4 | **Daily checks** (drift, tenant integrity, untagged columns, perimeter violations) | `sa-auditor`: read-only (`iam.securityReviewer`, `bigquery.metadataViewer`, Cloud Asset Inventory viewer). No data | Read-only; cannot change anything | Missed finding; tests G4, G6 |
| A5 | **Urgent revocation** | Break-glass runbook: suspend user, disable SA | Two approvers, alerted | Misuse; audited |
| A6 | **Tenant CI checks** (CTAS, tags, metrics, digest, SA, private endpoints) | GitHub required checks | Blocks merge | Bypass by admin; branch protection with no admin bypass |

```mermaid
flowchart LR
  classDef ok fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef sec fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef x fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  A1["A1 sa-tf-platform<br/>builds resources"]:::ok
  A2["A2 sa-iam-wiring<br/>(Security repo, 2-person)"]:::sec
  A3["A3 access request tool → AD"]:::ok
  A4["A4 sa-auditor<br/>read-only checks"]:::ok
  IAM["IAM policies"]:::sec
  MEM["Group membership"]:::ok
  A1 -.->|"denied setIamPolicy"| IAM
  A2 -->|"group bindings only"| IAM
  A3 -->|"approved add / remove"| MEM
  A4 -->|"reads, alerts"| IAM
  linkStyle 0 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

### Guardrails
**Org policies** (verify names in the corporate org): `iam.disableServiceAccountKeyCreation`, `iam.disableServiceAccountKeyUpload`, `iam.allowedPolicyMemberDomains` (corporate customer ID), `iam.automaticIamGrantsForDefaultServiceAccounts`, `iam.workloadIdentityPoolProviders` (GitHub only), `compute.vmExternalIpAccess` (deny), `compute.skipDefaultNetworkCreation`, `compute.requireOsLogin`, `compute.restrictSharedVpcHostProjects`, `storage.uniformBucketLevelAccess`, `storage.publicAccessPrevention`, `gcp.resourceLocations` (approved, e.g. Canada regions), `gcp.restrictNonCmekServices`, `ainotebooks.disableRootAccess`, `ainotebooks.disableFileDownloads`, `ainotebooks.restrictPublicIp`, `gcp.restrictServiceUsage`.

**IAM deny (ML Platform folder):** people → `actAs`, `getAccessToken`, `signBlob`/`signJwt`, `storage.objects.*` on `ml-*` buckets, `aiplatform.*.create`. Platform Terraform SA → every `setIamPolicy`, `actAs`, `getAccessToken`, BigQuery data read. Exception: break-glass. Draft: `infra/folder-policies/`.

---

## 13. Verification plan

**Proven in the sandbox:** tag access per member (FS3), derived tagged tables (FS1, R3), revocation timing (R1, R2, R8, R9, R10), revocation gaps (R4, R5a, R6), pipelines launched only by CI identity, view-only people, bucket isolation, actAs/tokenCreator bypass, and the project-wide risks behind D3 (EX4, EX5, MR3, MR5, EP5).

**Component results:** Feature Store 15/15, Experiments 9/9, Model Registry 14/15 (MR5), Endpoints 9/10 (EP5). Revocation: `docs/end_to_end/test-results.md`.

**Still to prove with the corporate org (sandbox cannot create AD groups or perimeters):**
| ID | Test | Expected |
|---|---|---|
| G1 | Add a person to `GCP-DATA-DEPOSITS-PII-READ` in AD | After sync, column readable |
| G2 | Remove them | After sync + ≤ 2 min, denied; record total time |
| G3 | Add / remove `sa-run-T` in the `-SVC` group (chosen SA mechanism) | Pipeline reads, then fails |
| G4 | Tenant member missing a data group | A4 reports it |
| G5 | Person removed while a pipeline runs | Pipeline unaffected (SA has its own membership) |
| G6 | Platform Terraform SA tries to grant any role | Denied |
| V1–V4 | Copy data to a project outside the perimeter (BigQuery, Storage, Vertex AI); TQA → Prod | Blocked |
| V5 | Valid token from a non-corporate device or IP | Blocked |
| V6–V7 | GitHub identity launches (allowed) and reads BigQuery data (blocked) | As stated |
| V8–V9 | VM reaches internet or `private.googleapis.com` | No |
| V10 | Promotion pull allowed; any other cross-perimeter call blocked | As stated |
| V11–V13 | Cross-tenant launch, MR5, EX5, EP5 between two tenant projects | Denied / not visible |

---

## 14. What we ask Security to approve
1. **Access = group membership, removal = revocation**, with the measured timing and the listed gaps and controls.
2. Tenancy: platform + one project per tenant (tenant = same data entitlement).
3. Two enforced perimeters with no egress, rules R1–R5.
4. Network baseline: no internet path, restricted Google APIs, private endpoints.
5. Separation of duties and the automation model: **automation builds and checks; only approved membership grants**.
6. Org policies, deny policies, CI checks and daily checks as mandatory guardrails.
7. Residual risks: the short window for earlier results or open sessions (R5a, R6), what people have already seen, GitHub-hosted runners outside the perimeter until self-hosted runners exist.
