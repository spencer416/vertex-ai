# Notebooks (Vertex AI Workbench): permissions, TQA only

**Rule 1, used as the user.** The person signs in inside the notebook with their own account and BigQuery runs **as the person**, with the person's own tags. The instance's service account is only the VM's identity and has **no data access**: no BigQuery, no tags, no storage, no Vertex AI.
**Rule 2, no outside network.** Private subnet, no external IP, no NAT, no route to the internet. Only Google APIs are reachable (Private Google Access). Python packages come from an approved Artifact Registry repo.
**Production has no notebooks.** Automation creates and deletes instances. Users cannot create them or pick the SA.
Solid = granted. Dashed red = deliberately not granted.

## TQA

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef bad fill:#ffe9e9,stroke:#d12f2f,color:#6b1111

  AUTO["sa-provisioner<br/>Terraform / CI automation<br/>on approved access request"]:::ext
  U["Real user dsN<br/>signs in inside the notebook<br/>with their own account"]:::human
  NB["sa-nb-dsN<br/>VM identity only<br/>no data access"]:::sa
  X["Public internet<br/>GitHub, PyPI, any website"]:::bad

  subgraph AML["AML project (TQA)"]
    INS["Workbench instance wb-dsN<br/>single user, no external IP"]:::res
    NET["Private subnet<br/>Private Google Access only<br/>no NAT, egress denied except Google APIs"]:::res
    AR["Artifact Registry<br/>approved Python packages"]:::res
    RES["Results dataset res-dsN"]:::res
    VX["Vertex AI<br/>pipelines, models, endpoints"]:::res
    BKT["buckets pl-*"]:::res
  end

  subgraph EDW["EDW project (TQA)"]
    TBL["Tagged tables and<br/>feature tables"]:::res
  end

  AUTO -->|"notebooks.admin<br/>serviceAccountUser on sa-nb-dsN<br/>create and delete"| INS
  INS -->|"VM runs as"| NB
  INS --- NET
  U -->|"notebooks.runner<br/>own instance only"| INS
  U -->|"BigQuery as THE USER<br/>jobUser + dataViewer + FGR on own tags"| TBL
  U -->|"dataViewer"| RES
  NB -->|"artifactregistry.reader<br/>logging.logWriter"| AR
  NB -.->|"no BigQuery, no tags"| TBL
  NB -.->|"no storage.*"| BKT
  NB -.->|"no aiplatform.user<br/>cannot launch or deploy"| VX
  U -.->|"no instance create, no actAs"| INS
  NET -.->|"no route"| X

  linkStyle 7,8,9,10,11 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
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
| | | AML project | `bigquery.jobUser` | Run own queries **as themselves** |
| | | EDW datasets | `dataViewer` + FGR on their own tags | Data access is the person's, not the VM's |
| | | `res-dsN` | `dataViewer` | Analyse results |
| | | never | `notebooks.instances.create`, `actAs`, `aiplatform.user`, `storage.*` | Cannot pick the SA, launch, or read buckets |
| | `sa-nb-dsN` (VM only) | AML project | `logging.logWriter` | Logs |
| | | approved AR repo | `artifactregistry.reader` | Install approved packages |
| | | never | **any BigQuery role, any policy tag**, `aiplatform.user`, `storage.*`, `tokenCreator` | A notebook that holds data access would give it to anyone at the keyboard without a login |
| Prod | everyone | prod | **none** | No notebooks |

**Network rules (TQA)**
- Subnet: Private Google Access on, no external IP on the instance, **no Cloud NAT**, no default internet route.
- Firewall: deny all egress except Google API ranges (`private.googleapis.com`, `199.36.153.8/30`) and DNS; allow IAP ingress only if you want SSH for admins.
- Org policy `compute.vmExternalIpAccess`: deny, on the TQA folder.
- Not blockable without VPC Service Controls: copying data from the notebook to **another Google project's** bucket or dataset over the Google API path. Record it and test VPC-SC with the colleague.
- Instance settings to test (exact metadata names to verify): disable root access, downloads and nbconvert, idle shutdown.
- Code has to leave the notebook by an approved private path (private Git or copy through the browser). Decision pending.

## Tests
| ID | Test | Expected | Needs |
|---|---|---|---|
| NB1 | User creates an instance or picks an SA | Denied | real user |
| NB2 | Automation creates `wb-ds1`, and deletes it on leave | Works | admin |
| NB3 | ds2 user opens `wb-ds1` | Denied (single user) | real user |
| NB4 | Before login: BigQuery from the notebook | **Fails** (VM SA has no data access) | real user |
| NB4a | After the user signs in: query tagged columns | Per the user's own tags | real user |
| NB4b | From the notebook, use the metadata-server token against BigQuery | Denied | real user or admin SSH |
| NB5 | Submit a pipeline or deploy a model | Denied | real user |
| NB6 | List `pl-ds*` buckets | Denied | real user |
| NB7 | Mint a token for another SA | Denied | real user |
| NB9 | Instance created on the default Compute SA | Record the bypass (Editor), then forbid | admin |
| NB11 | Read `res-ds1` and `feat_aml` | Allowed per the user's tags | real user |
| NB12 | Idle shutdown stops the VM | Yes | admin |
| NB-N1 | Instance has no external IP | True | admin |
| NB-N2 | `curl` to a public website and to `pypi.org` | Fails | admin SSH |
| NB-N3 | Reach `*.googleapis.com` (BigQuery, Artifact Registry) | Works (Private Google Access) | admin SSH |
| NB-N4 | `pip install` via the approved Artifact Registry repo vs PyPI | Repo works, PyPI fails | admin SSH |
| NB-N5 | `git clone` from GitHub | Fails (record the approved path) | admin SSH |
| NB-N6 | Copy data to a bucket in another project | Record (needs VPC-SC) | real user |
| NB-N7 | Sign-in works without internet (`gcloud auth application-default login --no-launch-browser`) | Record (token endpoint is a Google API) | real user |
| NB-N8 | Downloads, nbconvert, root disabled | Record what the UI still allows | real user |
| NB-P1 | Create a Workbench instance in a prod project | Denied | admin |
| NB-P2 | Workbench API in prod | Not enabled | admin |
