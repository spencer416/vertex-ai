# Model Registry: permissions, TQA and Prod

A Model is a versioned Vertex AI resource. Artifact in the owner's bucket. Label `data_tags` records the policy tags of the training data (a model is derived data). **Promotion TQA to Prod is pulled by a release job after approval; TQA never writes to Prod.**
Solid = granted. Dashed red = deliberately not granted.

## TQA

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["GitHub Actions<br/>(external trigger, WIF)"]:::ext
  SA["sa-dsN<br/>training pipeline"]:::sa
  AG["Vertex AI service agent"]:::sa
  U["Real user dsN<br/>view only"]:::human

  subgraph AML["AML project (Vertex AI, TQA)"]
    REG["Model Registry<br/>versions, label data_tags"]:::res
    BKT["bucket pl-dsN<br/>model artifact"]:::res
  end

  CI -->|"workloadIdentityUser"| SA
  SA -->|"aiplatform.user<br/>uploads new versions"| REG
  SA -->|"objectAdmin<br/>writes artifact"| BKT
  AG -->|"objectViewer? per bucket<br/>reads artifact at deploy (verify)"| BKT
  U -->|"aiplatform.viewer<br/>sees all models"| REG
  U -.->|"no upload, update, delete<br/>no alias change"| REG
  U -.->|"no storage.*"| BKT

  linkStyle 5,6 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Promotion and Production (pulled, no humans)

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef gate fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038

  GATE{"Approved release manifest<br/>data owner, model risk, change"}:::gate
  PM["sa-promote<br/>release job (CI project)"]:::sa
  TQAREG["TQA Model Registry<br/>approved version"]:::res
  TQAID["TQA identities<br/>sa-dsN, users"]:::human
  H["Any person"]:::human

  subgraph PROD["Prod AML project"]
    REGP["Prod Model Registry"]:::prod
    BKTP["Prod model bucket"]:::prod
    RUN["sa-prod-run<br/>scoring pipeline"]:::sa
  end

  GATE --> PM
  PM -->|"read only<br/>approved version"| TQAREG
  PM -->|"upload version"| REGP
  PM -->|"objectAdmin<br/>write once"| BKTP
  RUN -->|"aiplatform.user<br/>uses model"| REGP
  RUN -->|"objectViewer"| BKTP
  TQAID -.->|"no prod role"| REGP
  H -.->|"no role"| REGP

  linkStyle 6,7 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Permissions

| Env | Principal | Scope | Role | Why |
|---|---|---|---|---|
| TQA | `sa-dsN` | AML project | `aiplatform.user` | Upload versions from the pipeline |
| | | own bucket | `storage.objectAdmin` | Artifact |
| | service agent | `pl-dsN` | `storage.objectViewer` (verify, per bucket) | Reads artifact at deploy |
| | Real user | AML project | `aiplatform.viewer` | See models |
| | Real user | never | `aiplatform.user`, `storage.*` | No upload or alias change |
| Release | `sa-promote` | TQA artifact bucket | `objectViewer` (condition: `models/` prefix) and registry read | Reads only an approved version |
| | | Prod registry and bucket | upload and `objectAdmin`, write once | Creates the prod version |
| Prod | `sa-prod-run` | Prod registry, bucket | use model, `objectViewer` | Scoring |
| | people, TQA identities | Prod | **none** | |

Known tension: `aiplatform.user` bundles upload and alias update, so `sa-dsN` could move an alias in TQA. Test a custom role that allows jobs and uploads but not alias update (MR4).

## Tests
| ID | Test | Expected |
|---|---|---|
| MR1 | Pipeline as `sa-dsN` uploads a version with label `data_tags` | Works |
| MR2 | User uploads, updates, deletes | Denied |
| MR3 | ds2 user lists ds1's models | Visible (record) |
| MR4 | Move alias as `sa-dsN`, user, `sa-promote` | `sa-dsN` can (finding); user denied; custom role fix |
| MR5 | `sa-ds2` registers a model whose artifact is in `pl-ds1` | If it works, the service agent is a confused deputy |
| MR6 | User reads the artifact URI | Denied |
| MR7 | Promote only if the owner holds every tag in `data_tags` | Passes and fails correctly |
| MR8 | Audit of uploads and alias moves | Attributable |
| MR-P1 | Promotion without the approved manifest | Fails |
| MR-P2 | TQA identity writes to the prod registry or bucket | Denied |
| MR-P3 | `sa-promote` writes a TQA model or reads an unapproved one | Denied |
| MR-P4 | Image and artifact in prod match the approved digest | Yes |
