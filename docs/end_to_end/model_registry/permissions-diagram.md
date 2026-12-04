# Model Registry: permissions, TQA and Prod

**Access = group membership.** Models are registered by the tenant's pipeline SA and visible to every `aiplatform.viewer` of the project (MR3), so visibility is controlled by the tenant group. A model is derived data: its `data_tags` label lists the source tags, and promotion is allowed only if the tenant's `-SVC` data groups hold all of them (MR7).
Cross-tenant risk (MR5): Vertex AI reads model artifacts with its own service agent, so in a shared project one tenant's SA could register another tenant's artifact. Separate tenant projects remove this.
Yellow = group (membership = access, bound once). Solid = granted. Dashed red = not granted.

## TQA

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  P["Person (tenant T)"]:::human
  RUN["sa-run-T"]:::sa
  CI["sa-ci-T (GitHub WIF)"]:::ext
  GT["GCP-ML-TQA-T-DS"]:::grp

  subgraph TEN["ml-tqa-T"]
    REG["Model Registry<br/>versions, aliases,<br/>label data_tags"]:::res
    BKT["Tenant bucket<br/>model artifacts"]:::res
  end

  P -->|"member"| GT
  GT -->|"bound once: aiplatform.viewer"| REG
  RUN -->|"wiring: upload model versions"| REG
  RUN -->|"wiring: objectAdmin own bucket"| BKT
  CI -->|"wiring: set aliases after approval"| REG
  P -.->|"no upload, delete, alias change"| REG
  P -.->|"no storage.*"| BKT

  linkStyle 5,6 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Production (no humans)

```mermaid
flowchart LR
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038
  classDef gate fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66

  GATE{"Approved release<br/>-SVC groups hold all data_tags"}:::gate
  PRO["sa-promote<br/>runs inside prod"]:::sa
  REGP["Prod Model Registry"]:::prod
  H["Any person"]:::human
  GATE --> PRO
  PRO -->|"wiring: read TQA release repo,<br/>write prod registry"| REGP
  H -.->|"no prod group"| REGP

  linkStyle 2 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Group bindings (set once) and what removal does

| Group or wiring | Bound to | Remove a member → |
|---|---|---|
| `GCP-ML-TQA-<T>-DS` | `aiplatform.viewer` on `ml-tqa-T` | Tenant models hidden |
| `GCP-DATA-*-PII-READ-SVC` (via `sa-run-T`) | tags used for training | New training runs fail; promotion check fails because the tags are no longer held |
| Wiring `sa-run-T`, `sa-ci-T`, `sa-promote` | upload; aliases; promotion | n/a |

Recommendation from MR4: give `sa-run-T` a custom role without `models.update` if aliases are a promotion gate.

## Tests
MR1–MR8, MR-x: results in `test-results.md`.
