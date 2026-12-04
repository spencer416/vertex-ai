# Model Endpoints: permissions, TQA and Prod

**Access = group membership.** Calling an endpoint needs the predict-only role, which is granted once to the tenant's `-INVOKERS` group. The role is project-wide: one holder can call **every** endpoint in the project (EP5). The tenant project is therefore the boundary, and removing an app SA from `-INVOKERS` stops its calls. The deployed model runs as `sa-serve-T`, which has no data access. Deploys come only from CI.
Yellow = group (membership = access, bound once). Solid = granted. Dashed red = not granted.

## TQA (optional test endpoint)

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["sa-ci-T (GitHub WIF)"]:::ext
  SV["sa-serve-T<br/>model runs as"]:::sa
  APP["Test caller<br/>(person or app SA)"]:::human
  P["Person (tenant T)"]:::human
  GI["GCP-ML-TQA-T-INVOKERS"]:::grp
  GT["GCP-ML-TQA-T-DS"]:::grp

  subgraph TEN["ml-tqa-T"]
    EP["Endpoint<br/>deployed model"]:::res
    BKT["Tenant bucket<br/>artifact"]:::res
  end

  CI -->|"wiring: deploy, actAs sa-serve-T"| EP
  EP -->|"runs as"| SV
  SV -->|"wiring: objectViewer own bucket<br/>no BigQuery, no tags"| BKT
  APP -->|"member"| GI
  GI -->|"bound once: tngEndpointInvoker<br/>(predict only, project-wide)"| EP
  P -->|"member"| GT
  GT -->|"bound once: aiplatform.viewer"| EP
  P -.->|"no deploy, undeploy, delete"| EP

  linkStyle 7 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Production (private, no humans)

```mermaid
flowchart LR
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66

  CID["sa-ci-deploy-T<br/>protected prod environment"]:::ext
  SVP["sa-prod-serve-T"]:::sa
  APPP["Application SA"]:::sa
  GIP["GCP-ML-PROD-T-INVOKERS"]:::grp
  H["Any person"]:::human
  EPP["Private endpoint (PSC)<br/>or batch prediction"]:::prod

  CID -->|"wiring: deploy, canary, rollback"| EPP
  EPP -->|"runs as"| SVP
  APPP -->|"member"| GIP
  GIP -->|"bound once: tngEndpointInvoker"| EPP
  H -.->|"no prod group, private network only"| EPP

  linkStyle 4 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Group bindings (set once) and what removal does

| Group or wiring | Bound to | Remove a member → |
|---|---|---|
| `GCP-ML-<ENV>-<T>-INVOKERS` | custom `tngEndpointInvoker` (`endpoints.predict`, `get`) on `ml-<env>-T` | That app can no longer call any of the tenant's endpoints |
| `GCP-ML-TQA-<T>-DS` | `aiplatform.viewer` | Endpoints hidden |
| Wiring `sa-ci-T` / `sa-ci-deploy-T` | deploy; actAs `sa-serve-T` | n/a |
| Wiring `sa-serve-T` | `objectViewer` on own bucket | n/a |

## Tests
EP1–EP10: results in `test-results.md` (EP5 confirms the project-wide invoker scope).
