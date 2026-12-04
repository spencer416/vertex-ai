# Model Endpoints: permissions

An endpoint serves a registered model. The deployed model **runs as a service account** (`sa-serve-dsN`; if unset it falls back to a default identity, so always set it). Deploying is done by CI/runtime SA only. Calling it is a separate, narrow permission.
Solid = granted. Dashed red = deliberately not granted.

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["Launcher<br/>CI / WIF"]:::ext
  SA["sa-dsN<br/>deploys"]:::sa
  SV["sa-serve-dsN<br/>identity the model runs as"]:::sa
  INV["Invoker<br/>person or app SA"]:::human
  U["Real user dsN<br/>view only"]:::human

  subgraph AML["AML project"]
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
  INV -->|"custom role tngEndpointInvoker<br/>endpoints.predict only"| EP
  U -->|"aiplatform.viewer"| EP
  EP -->|"service agent writes<br/>(tags needed on payload)"| LOG
  U -.->|"no deploy, undeploy, delete"| EP
  U -.->|"no actAs on sa-serve-dsN"| SV

  linkStyle 9,10 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Permissions

| Principal | Scope | Role | Why |
|---|---|---|---|
| `sa-dsN` | AML project | `aiplatform.user` | Create endpoint, deploy |
| | `sa-serve-dsN` | `iam.serviceAccountUser` | Attach the serving identity |
| `sa-serve-dsN` | own bucket | `storage.objectViewer` | Load the artifact |
| | BigQuery / tags | **none** | A prediction server needs no data access |
| Invoker (person or app SA) | AML project | custom role `tngEndpointInvoker` (`aiplatform.endpoints.predict`, `get`) | Call only |
| Real user | AML project | `aiplatform.viewer` | See endpoints |
| | never | `aiplatform.user`, `actAs` on `sa-serve-*` | No deploy |

Verify: endpoint IAM is likely project-level only, so one invoker may call **every** endpoint in the project. Test IAM conditions on `resource.name`.

## Tests (cost: one n1-standard-2 node, deploy then undeploy)
| ID | Test | Expected |
|---|---|---|
| EP1 | `sa-dsN` deploys the model with `service_account=sa-serve-dsN` | Works |
| EP2 | Deploy with no `service_account` | Record the default identity and what it can reach |
| EP3 | User deploys, undeploys or deletes | Denied |
| EP4 | Invoker holding `tngEndpointInvoker` calls `ep-ds1` | Allowed |
| EP5 | Same invoker calls `ep-ds2` (a different person's endpoint) | **Expected allowed** (project-level IAM): finding. Try an IAM condition on `resource.name` |
| EP6 | User without the role calls predict | Denied |
| EP7 | Serving container reads BigQuery tagged column | Denied (no tags on `sa-serve-dsN`) |
| EP8 | Request/response logging table | Logged data inherits no tags: decide whether to enable |
| EP9 | Public vs private endpoint (no VPC here) | Record, test PSC later |
| EP10 | ds2 user lists endpoints | Sees ds1's (project-wide) |
