# Notebooks (Vertex AI Workbench instances): permissions

A Workbench instance is a VM. Code in the notebook runs as the **instance's service account** (unless the user signs in with their own credentials). Whoever can use the instance therefore gets that SA's reach. So the platform creates the instance with a locked-down `sa-nb-dsN`, and users only open their own instance.
Solid = granted. Dashed red = deliberately not granted.

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  PL["Platform (Terraform / CI)<br/>creates the instance"]:::ext
  U["Real user dsN"]:::human
  NB["sa-nb-dsN<br/>identity the notebook runs as"]:::sa

  subgraph AML["AML project"]
    INS["Workbench instance wb-dsN<br/>single user, no external IP"]:::res
    NET["VPC subnet<br/>Private Google Access"]:::res
    VX["Vertex AI<br/>pipelines, models, endpoints"]:::res
    BKT["buckets pl-*"]:::res
  end

  subgraph EDW["EDW project"]
    TBL["Tagged tables"]:::res
  end

  PL -->|"notebooks.admin<br/>serviceAccountUser on sa-nb-dsN"| INS
  INS -->|"runs as"| NB
  INS --- NET
  U -->|"notebooks.runner<br/>own instance only"| INS
  NB -->|"jobUser + dataViewer + FGR on own tags"| TBL
  U -.->|"no instance create<br/>no actAs"| INS
  NB -.->|"no aiplatform.user<br/>cannot launch or deploy"| VX
  NB -.->|"no storage.*"| BKT
  U -.->|"cannot open another<br/>person's instance"| INS

  linkStyle 5,6,7,8 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Permissions

| Principal | Scope | Role | Why |
|---|---|---|---|
| Platform (CI/Terraform) | AML project | `roles/notebooks.admin` + `serviceAccountUser` on `sa-nb-dsN` | Creates instances, picks the SA |
| Real user dsN | own instance | `roles/notebooks.runner` or instance owner (single user) | Open and use their instance |
| | never | `notebooks.instances.create`, `actAs` on any SA, `aiplatform.user` | User must not choose the SA |
| `sa-nb-dsN` | AML project | `bigquery.jobUser`, `logging.logWriter` | Queries and logs |
| | EDW datasets | `bigquery.dataViewer` + FGR on **the person's** tags | Notebook data access equals the person's |
| | never | `aiplatform.user`, `storage.*`, `tokenCreator` | Notebook can't launch jobs or read buckets |

Never leave the instance on the default Compute SA (`roles/editor`).

## Tests
| ID | Test | Expected |
|---|---|---|
| NB1 | User creates a Workbench instance, or picks an SA | Denied |
| NB2 | Platform creates `wb-ds1` with `sa-nb-ds1` | Works (`enable_costly`, stop after test) |
| NB3 | ds2 user opens `wb-ds1` | Denied (single user) |
| NB4 | In the notebook, query tagged columns | Per ds1 tags only |
| NB5 | In the notebook, submit a pipeline or deploy a model | Denied (no `aiplatform.user`) |
| NB6 | In the notebook, list `pl-ds*` buckets | Denied |
| NB7 | In the notebook, mint a token for another SA | Denied |
| NB8 | In the notebook, copy data to an outside bucket or dataset | Record (needs VPC-SC to block) |
| NB9 | Instance created on the default Compute SA | Record the bypass (Editor), then fix |
| NB10 | Credential mode: instance SA vs end-user credentials | Record which Workbench offers |
