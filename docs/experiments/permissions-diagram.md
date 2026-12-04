# Experiments (Vertex AI Experiments, metadata, TensorBoard): permissions

Experiments hold params, metrics and run metadata written by the pipeline's SA. Artifacts and TensorBoard logs sit in the owner's bucket. Metadata is **project-wide visible**, and metric values are derived from tagged data.
Solid = granted. Dashed red = deliberately not granted.

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["Launcher<br/>CI / WIF"]:::ext
  SA["sa-dsN<br/>pipeline"]:::sa
  U["Real user dsN<br/>view only"]:::human
  V2["Another person ds2<br/>view only"]:::human

  subgraph AML["AML project"]
    EXP["Experiment exp-dsN<br/>params, metrics, runs"]:::res
    TB["TensorBoard<br/>(optional)"]:::res
    BKT["bucket pl-dsN<br/>artifacts, TB logs"]:::res
  end

  CI -->|"workloadIdentityUser"| SA
  SA -->|"aiplatform.user<br/>logs params and metrics"| EXP
  SA -->|"aiplatform.user"| TB
  SA -->|"objectAdmin own bucket"| BKT
  U -->|"aiplatform.viewer<br/>own experiment"| EXP
  V2 -->|"aiplatform.viewer<br/>sees ds1's experiment too"| EXP
  U -.->|"no create, edit, delete runs"| EXP
  U -.->|"no storage.*<br/>no artifact content"| BKT

  linkStyle 6,7 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
  linkStyle 5 stroke:#c77a00,stroke-width:2px
```

Orange edge = a known leak path: viewing is project-wide, so any viewer sees everyone's metrics.

## Permissions

| Principal | Scope | Role | Why |
|---|---|---|---|
| `sa-dsN` | AML project | `aiplatform.user` | Create experiment runs, log params and metrics |
| | own bucket | `storage.objectAdmin` | Artifacts, TensorBoard logs |
| Real user dsN | AML project | `aiplatform.viewer` | View experiments and runs |
| | never | `aiplatform.user`, `storage.*` | No logging or deleting, no artifact content |

## Tests
| ID | Test | Expected |
|---|---|---|
| EX1 | Pipeline as `sa-dsN` logs params and metrics to `exp-dsN` | Works |
| EX2 | User views the experiment | Allowed |
| EX3 | User creates, edits or deletes an experiment or run | Denied |
| EX4 | ds2 user views `exp-ds1` | Visible (project-wide, record) |
| EX5 | Pipeline logs `mean(tenure_years)` (client-tagged) as a metric; ds2 (no client tag) reads it | **Leak:** derived value visible to a person without the tag. Rule: log only non-sensitive aggregates, or one project per team |
| EX6 | User opens artifact or TensorBoard log files | Denied (bucket) |
| EX7 | TensorBoard viewing (optional) | Record who can open it and via which identity |
| EX8 | Audit: who logged what | Attributable to `sa-dsN` |
