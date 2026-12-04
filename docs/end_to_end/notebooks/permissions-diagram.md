# Notebooks (Vertex AI Workbench): permissions, TQA only

A Workbench instance is a VM. Notebook code runs as the **instance's service account** (unless the user signs in with their own credentials). Whoever can use the instance gets that SA's reach. So **automation** creates each instance with a locked-down `sa-nb-dsN`, the user only opens their own, and the notebook is used to explore and write code. **Production has no notebooks.**
Solid = granted. Dashed red = deliberately not granted.

## TQA

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  AUTO["sa-provisioner<br/>Terraform / CI automation<br/>on approved access request"]:::ext
  U["Real user dsN"]:::human
  NB["sa-nb-dsN<br/>identity the notebook runs as"]:::sa
  GH["GitHub<br/>user branch, pull request"]:::ext

  subgraph AML["AML project (TQA)"]
    INS["Workbench instance wb-dsN<br/>single user, no external IP,<br/>idle shutdown"]:::res
    NET["VPC subnet<br/>Private Google Access"]:::res
    RES["Results dataset res-dsN"]:::res
    VX["Vertex AI<br/>pipelines, models, endpoints"]:::res
    BKT["buckets pl-*"]:::res
  end

  subgraph EDW["EDW project (TQA)"]
    TBL["Tagged tables and<br/>feature tables"]:::res
  end

  AUTO -->|"notebooks.admin<br/>serviceAccountUser on sa-nb-dsN<br/>create and delete"| INS
  INS -->|"runs as"| NB
  INS --- NET
  U -->|"notebooks.runner<br/>own instance only"| INS
  NB -->|"jobUser + dataViewer + FGR on own tags"| TBL
  NB -->|"dataViewer"| RES
  U -->|"own GitHub identity<br/>push a branch, open a PR"| GH
  U -.->|"no instance create, no actAs"| INS
  NB -.->|"no aiplatform.user<br/>cannot launch or deploy"| VX
  NB -.->|"no storage.*"| BKT
  U -.->|"cannot open another<br/>person's instance"| INS

  linkStyle 7,8,9,10 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Production: none

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038

  H["Any person or automation"]:::human
  P["Prod projects<br/>Workbench API not enabled<br/>notebooks.instances.create denied"]:::prod
  H -.->|"no notebook, ever"| P

  linkStyle 0 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Permissions

| Env | Principal | Scope | Role | Why |
|---|---|---|---|---|
| TQA | `sa-provisioner` | AML project | `notebooks.admin` + `serviceAccountUser` on `sa-nb-dsN` | Create and delete instances, choose the SA |
| | Real user dsN | own instance | `notebooks.runner` or single-user owner | Open and use it |
| | Real user | never | `notebooks.instances.create`, `actAs`, `aiplatform.user` | User must not pick the SA |
| | `sa-nb-dsN` | AML project | `bigquery.jobUser`, `logging.logWriter` | Queries, logs |
| | | EDW datasets | `dataViewer` + FGR on **the person's** tags | Notebook access equals the person's |
| | | `res-dsN` | `dataViewer` | Analyse results |
| | | never | `aiplatform.user`, `storage.*`, `tokenCreator` | No launch, no buckets |
| Prod | everyone | prod | **none** | No notebooks |

Never leave an instance on the default Compute SA (`roles/editor`). Code reaches `main` only through a reviewed PR, so the notebook never writes to production.

## Tests
| ID | Test | Expected |
|---|---|---|
| NB1 | User creates an instance or picks an SA | Denied |
| NB2 | Automation creates `wb-ds1` as `sa-nb-ds1`, and deletes it on leave | Works |
| NB3 | ds2 user opens `wb-ds1` | Denied |
| NB4 | In the notebook, query tagged columns | Per ds1 tags |
| NB5 | In the notebook, submit a pipeline or deploy a model | Denied |
| NB6 | In the notebook, list `pl-ds*` buckets | Denied |
| NB7 | In the notebook, mint a token for another SA | Denied |
| NB8 | In the notebook, copy data to an outside target | Record (needs VPC-SC) |
| NB9 | Instance on the default Compute SA | Record the bypass, then fix |
| NB10 | Credential mode: instance SA vs end-user | Record |
| NB11 | In the notebook, read `res-ds1` and `feat_aml` | Allowed per tags |
| NB12 | Idle shutdown stops the VM | Yes (cost) |
| NB-P1 | Create a Workbench instance in a prod project | Denied |
| NB-P2 | Workbench API in prod | Not enabled |
