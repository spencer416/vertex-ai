# Experiments (Vertex AI Experiments, metadata, TensorBoard): permissions, TQA and Prod

**Access = group membership.** Experiments are written by the tenant's pipelines and **visible to everyone with `aiplatform.viewer` on the project** (EX4). That is why each tenant has its own project and its own `GCP-ML-<ENV>-<T>-DS` group: removing a person from that group hides every run, metric and artifact of the tenant (test R9).
Metrics can leak tagged data (EX5): a metric is derived data that policy tags do not protect. Log only allow-listed model metrics.
Yellow = group (membership = access, bound once). Solid = granted. Dashed red = not granted.

## TQA

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000
  classDef bad fill:#ffe9e9,stroke:#d12f2f,color:#6b1111

  P["Person (tenant T)"]:::human
  O["Person of another tenant"]:::human
  RUN["sa-run-T"]:::sa
  GT["GCP-ML-TQA-T-DS"]:::grp

  subgraph TEN["ml-tqa-T"]
    EXP["Experiments, runs,<br/>params, metrics, TensorBoard"]:::res
    BKT["Tenant bucket<br/>artifacts"]:::res
  end
  LEAK["Metric derived from a tagged column<br/>(e.g. mean of a PII field)"]:::bad

  P -->|"member"| GT
  GT -->|"bound once: aiplatform.viewer"| EXP
  RUN -->|"wiring: aiplatform.user on own project<br/>writes runs and metrics"| EXP
  RUN -->|"wiring: objectAdmin own bucket"| BKT
  P -.->|"no create, no delete, no storage.*"| BKT
  O -.->|"not in GCP-ML-TQA-T-DS:<br/>project not visible"| EXP
  EXP -.->|"CI metric allow-list blocks"| LEAK

  linkStyle 4,5,6 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Production (no humans)

```mermaid
flowchart LR
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66

  PR["sa-prod-run-T"]:::sa
  EXPP["Prod run metadata<br/>(monitoring)"]:::prod
  REP["Exported, approved report"]:::prod
  H["Any person"]:::human
  PR -->|"wiring: writes"| EXPP
  EXPP -->|"scheduled export"| REP
  H -.->|"no prod group; reports only"| EXPP

  linkStyle 2 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Group bindings (set once) and what removal does

| Group or wiring | Bound to | Remove a member → |
|---|---|---|
| `GCP-ML-TQA-<T>-DS` | `aiplatform.viewer` on `ml-tqa-T` | All experiments, runs and metrics of the tenant hidden (R9) |
| Wiring `sa-run-T` | `aiplatform.user` on own project, own bucket | n/a |
| Prod | no group for people | — |

## Tests
EX1–EX6: results in `test-results.md`. Visibility removal: R9 (architecture doc, section 3).
