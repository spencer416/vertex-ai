# Model Registry: permissions

Model = versioned resource in the AML project, artifact stored in the owner's bucket, label `data_tags` records which policy tags the training data carried (a model is derived data).
Solid = granted. Dashed red = deliberately not granted.

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["Launcher<br/>CI / WIF"]:::ext
  SA["sa-dsN<br/>training pipeline"]:::sa
  PR["sa-promote<br/>CI promotion job"]:::sa
  AG["Vertex AI service agent"]:::sa
  U["Real user dsN<br/>view only"]:::human

  subgraph AML["AML project"]
    REG["Model Registry<br/>models, versions, aliases<br/>label data_tags"]:::res
    BKT["bucket pl-dsN<br/>model artifact"]:::res
  end

  CI -->|"workloadIdentityUser"| SA
  CI -->|"workloadIdentityUser"| PR
  SA -->|"aiplatform.user<br/>upload new versions"| REG
  SA -->|"objectAdmin<br/>writes artifact"| BKT
  PR -->|"models.update only<br/>moves alias champion"| REG
  AG -->|"objectViewer?<br/>reads artifact at deploy (verify)"| BKT
  U -->|"aiplatform.viewer<br/>sees all models"| REG
  U -.->|"no upload, update, delete<br/>no alias change"| REG
  U -.->|"no storage.*"| BKT

  linkStyle 7,8 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Permissions

| Principal | Scope | Role | Why |
|---|---|---|---|
| `sa-dsN` | AML project | `aiplatform.user` | Upload models and versions from the pipeline |
| | own bucket | `storage.objectAdmin` | Model artifact |
| `sa-promote` | AML project | custom role `tngModelPromoter` (models update + get/list only) | Only CI moves the alias |
| Vertex AI service agent | `pl-dsN` | `storage.objectViewer` (verify, scope it per bucket) | Reads the artifact at deploy |
| Real user dsN | AML project | `aiplatform.viewer` | See models |
| | never | `aiplatform.user`, `storage.*` | No upload, no promote |

Known tension: `aiplatform.user` bundles upload and alias update, so `sa-dsN` can also move aliases. Test a custom role for the runtime SA that creates jobs and uploads but cannot update (MR4).

## Tests
| ID | Test | Expected |
|---|---|---|
| MR1 | Pipeline as `sa-dsN` trains a tiny sklearn model, uploads a version with label `data_tags` | Works, artifact in `pl-dsN` |
| MR2 | User uploads, updates or deletes a model | Denied |
| MR3 | ds2 user lists models | Sees ds1's models (project-wide visibility, record) |
| MR4 | Move alias `champion` as `sa-dsN`, as user, as `sa-promote` | Expected: `sa-dsN` can with `aiplatform.user` (finding); user denied; only `sa-promote` after the custom-role fix |
| MR5 | `sa-ds2` registers a model whose artifact URI is `gs://…-pl-ds1/…` | If it succeeds, the service agent is a confused deputy (finding); fix with per-bucket grants only |
| MR6 | User reads the artifact URI | Denied (bucket) |
| MR7 | CI rule: promote only if the caller holds every tag in `data_tags` | Check passes and fails correctly |
| MR8 | Audit: upload and alias changes attributable | Yes |
