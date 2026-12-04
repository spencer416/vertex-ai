# Feature Store (offline only): permissions, TQA and Prod

Offline store = **BigQuery feature tables in the EDW project** (same policy tags as the sources). The Vertex AI **Feature Group / Features** are metadata in the AML project pointing at those tables. BigQuery decides who reads feature values. Vertex AI IAM only guards the metadata.
Solid = granted. Dashed red = deliberately not granted. FGR = `datacatalog.categoryFineGrainedReader`.

## TQA

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["GitHub Actions<br/>(external trigger, WIF)"]:::ext
  FW["sa-feat<br/>feature pipeline"]:::sa
  SA["sa-dsN<br/>training"]:::sa
  NBK["sa-nb-dsN<br/>notebook identity"]:::sa
  U["Real user dsN<br/>view only"]:::human

  subgraph EDW["EDW project (TQA)"]
    SRC["Source tables<br/>tagged columns"]:::res
    FT["feat_aml.customer_features<br/>OFFLINE STORE (BigQuery)<br/>same tags on columns"]:::res
  end

  subgraph AML["AML project (Vertex AI, TQA)"]
    FG["Feature Group + Features<br/>metadata only"]:::res
  end

  CI -->|"workloadIdentityUser"| FW
  FW -->|"viewer + FGR on 3 tags"| SRC
  FW -->|"dataEditor<br/>INSERT SELECT, tags kept"| FT
  FW -->|"aiplatform.user<br/>maintains Feature Group"| FG
  SA -->|"dataViewer + FGR own tags<br/>training reads"| FT
  NBK -->|"dataViewer + FGR own tags<br/>explore features"| FT
  U -->|"aiplatform.viewer"| FG
  U -->|"dataViewer + FGR own tags"| FT
  FG -.->|"points to"| FT
  U -.->|"no create, update, delete"| FG

  linkStyle 9 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Production (no humans)

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["GitHub Actions<br/>prod environment, schedule"]:::ext
  PR["sa-prod-run"]:::sa
  H["Any person<br/>(data scientist, platform)"]:::human
  T["TQA identities<br/>sa-dsN, sa-feat, users"]:::human

  subgraph EDWP["EDW project (Prod)"]
    SRCP["Prod source tables<br/>tagged columns"]:::prod
    FTP["feat_aml_prod<br/>OFFLINE STORE"]:::prod
  end
  subgraph AMLP["AML project (Prod)"]
    FGP["Feature Group (prod)"]:::prod
  end

  CI -->|"workloadIdentityUser"| PR
  PR -->|"viewer + FGR on its tags"| SRCP
  PR -->|"dataEditor, tags kept"| FTP
  PR -->|"aiplatform.user"| FGP
  FGP -.->|"points to"| FTP
  H -.->|"no role on prod data"| FTP
  H -.->|"no role"| FGP
  T -.->|"no prod role at all"| SRCP

  linkStyle 5,6,7 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Permissions

| Env | Principal | Scope | Role | Why |
|---|---|---|---|---|
| TQA | `sa-feat` | source datasets | `dataViewer` + FGR on the 3 tags | Reads source columns |
| | | `feat_aml` | `dataEditor` | Writes features (table created tagged first) |
| | | AML project | `aiplatform.user`, `bigquery.jobUser` | Feature Group, queries |
| | `sa-dsN`, `sa-nb-dsN` | `feat_aml` | `dataViewer` + FGR on own tags | Training and exploration |
| | Real user | AML project | `aiplatform.viewer`, `bigquery.jobUser` | View metadata, own queries |
| | | `feat_aml` | `dataViewer` + FGR own tags | Read features as themselves |
| | Real user | never | `aiplatform.user`, feature admin roles | No create or delete |
| Prod | `sa-prod-run` | prod sources, `feat_aml_prod` | `dataViewer` + FGR / `dataEditor` | Builds prod features on schedule |
| | people, TQA identities | prod | **none** | No path to prod data |

## Tests
| ID | Test | Expected |
|---|---|---|
| FS1 | Create `customer_features` with tagged columns, then `INSERT … SELECT` as `sa-feat` | Tags stay |
| FS2 | CTAS the same table (negative control) | No tags: never use |
| FS3 | ds1, ds2, ds3 read each feature column | Matches the tag matrix |
| FS4 | Point-in-time training query as `sa-dsN` | Entitled columns only |
| FS5 | User lists Feature Group | Allowed |
| FS6 | User creates, edits, deletes Feature Group | Denied |
| FS7 | Creator without BigQuery access creates a Feature Group | Record |
| FS8 | View over the feature table: tags carry over? | Record |
| FS9 | Feature Group in AML, table in EDW | Works cross-project |
| FS10 | Audit: who read which feature columns | Attributable to `sa-dsN` |
| FS-P1 | Any person queries `feat_aml_prod` or lists the prod Feature Group | Denied |
| FS-P2 | Prod features build only through CI schedule as `sa-prod-run` | Yes; manual run denied |
| FS-P3 | TQA SA or user reads prod EDW | Denied |
