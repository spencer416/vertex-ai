# End to end: data scientist process (TQA to production)

Top to bottom. **Access at every stage comes from group membership.** Removing a person or SA from a group ends that stage's access. Humans explore and review in TQA; production is fully automated with no human access. Group names: see `README.md`.

Legend: blue = human, purple = automation (CI), orange = service account at work, green = resource, red = approval gate, pink = production, yellow = group (membership = access).

```mermaid
flowchart TB
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef auto fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef gate fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000

  subgraph S0["0  Onboarding: join groups (no IAM change)"]
    T0["Once per tenant: platform builds resources,<br/>IAM team binds the groups once"]:::auto
    REQ["Person requests groups<br/>tenant DS group + data groups"]:::human
    A0{"Tenant owner and data steward<br/>approve in the access request tool"}:::gate
    GP["Person added to<br/>GCP-ML-TQA-T-DS, GCP-DATA-*-PII-READ"]:::grp
    GS["sa-run-T added to<br/>GCP-DATA-*-PII-READ-SVC<br/>(steward-approved, once per tenant)"]:::grp
    T0 --> GS
    REQ --> A0 --> GP
  end

  subgraph S1["1  Explore in TQA (notebook, as the user)"]
    NB["Workbench, no internet<br/>person signs in; BigQuery runs as the person<br/>sees only the tags of their data groups"]:::human
    GITP["Code leaves through an approved private path<br/>into a GitHub branch"]:::human
    NB --> GITP
  end

  subgraph S2["2  Code review (GitHub)"]
    PR["Pull request"]:::human
    CHK["CI checks: derived tables carry source tags,<br/>no CTAS, metric allow-list, image digest"]:::auto
    A2{"Tenant approvers review<br/>(GCP-ML-T-APPROVERS)"}:::gate
    PR --> CHK --> A2
  end

  subgraph S3["3  Run in TQA (CI launches, SA runs)"]
    DISP["GitHub Actions, WIF<br/>as sa-ci-T (wiring: actAs on own SAs)"]:::auto
    RUN["Pipelines run as sa-run-T<br/>reads data via its -SVC data groups<br/>writes TAGGED feature and result tables"]:::sa
    EXP["Experiments, Model Registry,<br/>test endpoint (as sa-serve-T)"]:::res
    DISP --> RUN --> EXP
  end

  subgraph S4["4  Review results (view only)"]
    VIEW["Person views runs, metrics, models, res_T<br/>via GCP-ML-TQA-T-DS"]:::human
  end

  subgraph S5["5  Promotion gate"]
    A5{"Approvals: tenant approvers,<br/>data steward, model risk, change"}:::gate
    CHKP["CI: tenant's -SVC groups hold every tag<br/>in the model's data_tags"]:::auto
    A5 --> CHKP
  end

  subgraph S6["6  Production (no humans)"]
    PULL["sa-promote pulls the approved release"]:::prod
    PRUN["sa-prod-run-T in prod -SVC data groups<br/>scheduled feature + scoring pipelines"]:::prod
    PSERVE["Private endpoint as sa-prod-serve-T<br/>callers in GCP-ML-PROD-T-INVOKERS"]:::prod
    PULL --> PRUN --> PSERVE
  end

  subgraph S7["7  Offboarding = remove from groups"]
    LEAVE["Leaver or mover: removed in AD"]:::grp
    LSA["Retired workload: sa-run-T removed<br/>from -SVC groups (or SA disabled)"]:::grp
    GONE["After sync (up to ~1 h) + IAM propagation:<br/>BigQuery denied, tagged derived tables denied,<br/>Vertex AI views gone. No IAM edit"]:::gate
    LEAVE --> GONE
    LSA --> GONE
  end

  GP --> NB
  GS --> RUN
  GITP --> PR
  A2 --> DISP
  EXP --> VIEW
  VIEW -.->|"iterate"| NB
  VIEW -->|"good model"| A5
  CHKP --> PULL
  PSERVE -.-> LEAVE
```

## Who does what at each stage

| Stage | Who acts | Access comes from | Removal from group means |
|---|---|---|---|
| 0 Onboarding | person requests; tenant owner and steward approve | AD membership (people), `-SVC` membership (SAs) | n/a |
| 1 Explore | person in notebook, **as themselves** | `GCP-ML-TQA-T-DS` (notebook) + `GCP-DATA-*-PII-READ` (data) | Notebook and data denied |
| 2 Review | person, CI | GitHub; `GCP-ML-T-APPROVERS` | Cannot approve |
| 3 Run | CI as `sa-ci-T`, pipeline as `sa-run-T` | Wiring (launch); `GCP-DATA-*-PII-READ-SVC` (data) | Pipelines fail at the first read of a tagged column |
| 4 Review results | person | `GCP-ML-TQA-T-DS` | Runs, experiments, models no longer visible |
| 5 Promotion | approvers, CI | GitHub environments | — |
| 6 Production | CI and schedules | Prod `-SVC` groups, `-INVOKERS` | Prod workload or app loses access |
| 7 Offboarding | access request tool | — | Everything above, after sync and propagation |

## What removal does not cover (and the control)
From the revocation tests (`../architecture/secure-ml-platform-design.md`, section 3):
- **Untagged copies** (CTAS, exports) stay readable to whoever can read the copy → derived data must be created with the source tags; CTAS is blocked in CI.
- **Results already fetched or held open** (earlier query results, open read sessions) can outlive the removal for a while → see the measured results; for urgent cases, disable the account or SA.
- **Data already in someone's head or screen** → out of scope for IAM; covered by device and VPC-SC controls.

## Why production looks different
- **No humans.** No group gives a person any prod role. Break-glass only, logged.
- **No notebooks.** The Workbench API is not enabled in prod.
- **Code from `main` only**, images by digest. **Prod pulls**; TQA never pushes.
- **Separate prod groups** for workloads, so TQA membership never implies prod access.
