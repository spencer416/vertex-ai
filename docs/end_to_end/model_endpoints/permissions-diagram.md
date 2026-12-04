# Model Endpoints: permissions, TQA and Prod

An endpoint serves a registered model. The deployed model **runs as a service account** (`sa-serve-dsN` in TQA, `sa-prod-serve` in Prod). If unset it falls back to a default identity, so always set it. Deploying is done by CI only. Calling is a separate, narrow permission.
Solid = granted. Dashed red = deliberately not granted.

## TQA (optional test endpoint)

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["GitHub Actions<br/>(external trigger, WIF)"]:::ext
  SA["sa-dsN<br/>deploys"]:::sa
  SV["sa-serve-dsN<br/>identity the model runs as"]:::sa
  INV["Invoker<br/>person or app SA"]:::human
  U["Real user dsN<br/>view only"]:::human

  subgraph AML["AML project (Vertex AI, TQA)"]
    EP["Endpoint ep-dsN<br/>deployed model"]:::res
    REG["Model Registry"]:::res
    BKT["bucket pl-dsN<br/>artifact"]:::res
    LOG["Request / response log<br/>BigQuery table"]:::res
  end

  CI -->|"workloadIdentityUser"| SA
  SA -->|"aiplatform.user<br/>endpoints deploy"| EP
  SA -->|"serviceAccountUser<br/>on sa-serve-dsN only"| SV
  SV -->|"objectViewer own bucket<br/>no BigQuery, no tags"| BKT
  EP -->|"runs as"| SV
  EP -->|"model from"| REG
  INV -->|"custom role tngEndpointInvoker<br/>predict only"| EP
  U -->|"aiplatform.viewer"| EP
  EP -->|"service agent writes<br/>(payload has no tags)"| LOG
  U -.->|"no deploy, undeploy, delete"| EP
  U -.->|"no actAs on sa-serve-dsN"| SV

  linkStyle 9,10 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Production (private, no humans)

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef gate fill:#ffe9e9,stroke:#d12f2f,color:#6b1111

  GATE{"Approved release<br/>protected prod environment"}:::gate
  CI["sa-ci-deploy<br/>GitHub Actions"]:::ext
  SV["sa-prod-serve<br/>identity the model runs as"]:::sa
  APP["Application or batch job<br/>invoker SA"]:::sa
  H["Any person"]:::human

  subgraph PROD["Prod AML project"]
    EPP["Private endpoint<br/>(PSC) or batch prediction"]:::prod
    REGP["Prod Model Registry"]:::prod
    BKTP["Prod model bucket"]:::prod
    LOGP["Prod request log<br/>tagged table"]:::prod
  end

  GATE --> CI
  CI -->|"aiplatform.user<br/>deploy, canary, rollback"| EPP
  CI -->|"serviceAccountUser<br/>on sa-prod-serve only"| SV
  SV -->|"objectViewer"| BKTP
  EPP -->|"runs as"| SV
  EPP -->|"model from"| REGP
  APP -->|"tngEndpointInvoker<br/>predict only"| EPP
  EPP -->|"logs to"| LOGP
  H -.->|"no deploy, no predict,<br/>no console"| EPP

  linkStyle 8 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Permissions

| Env | Principal | Scope | Role | Why |
|---|---|---|---|---|
| TQA | `sa-dsN` | AML project | `aiplatform.user` | Deploy a test endpoint |
| | | `sa-serve-dsN` | `serviceAccountUser` | Attach the serving identity |
| | `sa-serve-dsN` | own bucket | `objectViewer` | Load artifact. No BigQuery, no tags |
| | Invoker | AML project | custom `tngEndpointInvoker` (`endpoints.predict`, `get`) | Call only |
| | Real user | AML project | `aiplatform.viewer` | See endpoints |
| | Real user | never | `aiplatform.user`, `actAs` on `sa-serve-*` | No deploy |
| Prod | `sa-ci-deploy` | prod AML project | `aiplatform.user`, `serviceAccountUser` on `sa-prod-serve` | Deploy and roll back after approval |
| | `sa-prod-serve` | prod bucket | `objectViewer` | Load model |
| | App invoker SA | prod AML project | `tngEndpointInvoker` | Predict |
| | People | prod | **none** | |

Verify: endpoint IAM is likely project-level only, so one invoker may call every endpoint in the project. Test IAM conditions on `resource.name`.

## Tests (cost: one n1-standard-2 node, deploy then undeploy)
| ID | Test | Expected |
|---|---|---|
| EP1 | `sa-dsN` deploys with `service_account=sa-serve-dsN` | Works |
| EP2 | Deploy with no `service_account` | Record the default identity and its reach |
| EP3 | User deploys, undeploys, deletes | Denied |
| EP4 | Invoker with `tngEndpointInvoker` calls `ep-ds1` | Allowed |
| EP5 | Same invoker calls `ep-ds2` | Expected allowed (project-level IAM): finding; try IAM condition |
| EP6 | User without the role calls predict | Denied |
| EP7 | Serving container reads a tagged BigQuery column | Denied |
| EP8 | Request logging table | Payload carries no tags: decide |
| EP9 | Public vs private endpoint | Record; PSC in prod |
| EP10 | ds2 user lists ds1's endpoints | Visible (project-wide) |
| EP-P1 | Prod deploy outside CI or without the approved release | Denied |
| EP-P2 | Person calls the prod endpoint | Denied |
| EP-P3 | Rollback by CI moves the alias back | Works |
