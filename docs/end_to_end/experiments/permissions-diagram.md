# Experiments (Vertex AI Experiments, metadata, TensorBoard): permissions, TQA and Prod

Experiments hold params, metrics and run metadata written by the pipeline's SA. Artifacts sit in the owner's bucket. Metadata is **project-wide visible**, and metric values are derived from tagged data. In **Prod** nobody views experiments: the pipeline writes monitoring metrics and an approved aggregate export is the only thing people see.
Solid = granted. Dashed red = deliberately not granted. Orange = known leak path.

## TQA

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["GitHub Actions<br/>(external trigger, WIF)"]:::ext
  SA["sa-dsN<br/>pipeline"]:::sa
  U["Real user dsN<br/>view only"]:::human
  V2["Another person ds2<br/>view only"]:::human

  subgraph AML["AML project (Vertex AI, TQA)"]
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

## Production (nobody views, approved export only)

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038

  RUN["sa-prod-run<br/>prod pipelines"]:::sa
  H["Any person<br/>(data scientist, platform)"]:::human

  subgraph PROD["Prod AML project"]
    EXPP["Experiments and run metadata<br/>(monitoring)"]:::prod
    EXPORT["Approved aggregate metrics<br/>BigQuery metrics_prod, no row data"]:::prod
  end

  RUN -->|"aiplatform.user<br/>writes metrics"| EXPP
  RUN -->|"dataEditor<br/>publishes approved aggregates"| EXPORT
  H -->|"dataViewer on export only<br/>via dashboard or report"| EXPORT
  H -.->|"no aiplatform role<br/>no console"| EXPP

  linkStyle 3 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Permissions

| Env | Principal | Scope | Role | Why |
|---|---|---|---|---|
| TQA | `sa-dsN` | AML project | `aiplatform.user` | Log params, metrics, runs |
| | | own bucket | `objectAdmin` | Artifacts, TensorBoard logs |
| | Real user dsN | AML project | `aiplatform.viewer` | View experiments |
| | | never | `aiplatform.user`, `storage.*` | No logging, deleting, artifact content |
| Prod | `sa-prod-run` | prod AML project | `aiplatform.user` | Writes monitoring metrics |
| | | `metrics_prod` | `dataEditor` | Publishes approved aggregates |
| | People | `metrics_prod` | `dataViewer` | Reports only |
| | People | prod Vertex AI | **none** | |

## Tests
| ID | Test | Expected |
|---|---|---|
| EX1 | Pipeline as `sa-dsN` logs params and metrics to `exp-dsN` | Works |
| EX2 | User views the experiment | Allowed |
| EX3 | User creates, edits, deletes an experiment or run | Denied |
| EX4 | ds2 user views `exp-ds1` | Visible (record) |
| EX5 | Pipeline logs `mean(tenure_years)` (client-tagged); ds2 (no client tag) reads it | **Leak** of a derived value. Rule: log only non-sensitive aggregates, or one project per team |
| EX6 | User opens artifact or TensorBoard log files | Denied |
| EX7 | TensorBoard viewing (optional) | Record |
| EX8 | Audit: who logged what | Attributable |
| EX-P1 | Person lists prod experiments | Denied |
| EX-P2 | Person reads `metrics_prod` | Allowed, aggregates only |
