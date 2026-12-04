# Feature Store (offline only): permissions

Offline store = **BigQuery feature tables in the EDW project** (same policy tags as the sources). The Vertex AI **Feature Group / Features** are metadata in the AML project that point to those tables. BigQuery decides who reads feature values. Vertex AI IAM only guards the metadata.
Solid = granted. Dashed red = deliberately not granted. FGR = `datacatalog.categoryFineGrainedReader`.

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["Launcher<br/>CI / WIF"]:::ext
  FW["sa-feat<br/>feature pipeline"]:::sa
  SA["sa-dsN<br/>training / consumer"]:::sa
  U["Real user dsN<br/>view only"]:::human

  subgraph EDW["EDW project"]
    SRC["Source tables<br/>tagged columns"]:::res
    FT["feat_aml.customer_features<br/>OFFLINE STORE (BigQuery)<br/>same tags on columns"]:::res
  end

  subgraph AML["AML project (Vertex AI)"]
    FG["Feature Group + Features<br/>metadata only"]:::res
  end

  CI -->|"workloadIdentityUser"| FW
  FW -->|"viewer + FGR on 3 tags"| SRC
  FW -->|"dataEditor<br/>INSERT SELECT, tags kept"| FT
  FW -->|"aiplatform.user<br/>maintains Feature Group"| FG
  SA -->|"dataViewer + FGR on own tags<br/>point-in-time reads"| FT
  U -->|"aiplatform.viewer<br/>sees feature metadata"| FG
  U -->|"dataViewer + FGR on own tags"| FT
  FG -.->|"points to"| FT
  U -.->|"no create, update, delete"| FG

  linkStyle 8 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Permissions

| Principal | Scope | Role | Why |
|---|---|---|---|
| `sa-feat` | EDW source datasets | `bigquery.dataViewer` + FGR on the 3 tags | Reads source columns |
| | `feat_aml` dataset | `bigquery.dataEditor` | Writes feature rows (tagged table created first) |
| | AML project | `aiplatform.user`, `bigquery.jobUser` | Maintains the Feature Group, runs queries |
| `sa-dsN` | `feat_aml` | `bigquery.dataViewer` + FGR on own tags | Reads only features it is entitled to |
| Real user dsN | AML project | `aiplatform.viewer`, `bigquery.jobUser` | See metadata, run own queries |
| | `feat_aml` | `bigquery.dataViewer` + FGR on own tags | Read features as themselves |
| Real user | **never** | `aiplatform.user`, `featurestore*` admin roles | No create or delete |
| Vertex AI service agent | | none for offline reads (verify) | Needed only for online sync |

## Tests
| ID | Test | Expected |
|---|---|---|
| FS1 | Create `customer_features` with tagged columns first, then `INSERT … SELECT` as `sa-feat` | Tags stay on the columns |
| FS2 | CTAS the same table (negative control) | Columns have **no** tags: do not use |
| FS3 | ds1, ds2, ds3 read each feature column through BigQuery | Matches the tag matrix |
| FS4 | Point-in-time training query as `sa-dsN` | Only entitled feature columns return |
| FS5 | User lists the Feature Group and Features | Allowed |
| FS6 | User creates, edits or deletes a Feature Group | Denied |
| FS7 | Creator without BigQuery access creates a Feature Group on the table | Record whether it validates access |
| FS8 | View over the feature table: do tags carry over? | Record (authorized-view trap) |
| FS9 | Feature Group created in AML but table in EDW | Works (cross-project, same region) |
| FS10 | Audit: who read which feature columns | Attributable to `sa-dsN` |
