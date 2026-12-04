# Permissions diagrams

Renders on GitHub and in any Mermaid viewer. Solid arrow = granted. Dashed red = deliberately **not** granted.
Roles are abbreviated: **FGR** = `datacatalog.categoryFineGrainedReader`, **viewer/jobUser** = `bigquery.dataViewer` / `bigquery.jobUser`.

## 1. Who can do what

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  CI["Launcher<br/>GitHub Actions + WIF<br/>(your corporate system)"]:::ext
  U["Real user (mapped to dsN)<br/>view only"]:::human
  SA["Runtime SA sa-dsN<br/>pipeline runs as this"]:::sa

  subgraph AML["AML project (Vertex AI)"]
    RUNS["Vertex AI pipeline runs<br/>status, graph, metrics, logs"]:::res
    BKT["Bucket pl-dsN<br/>pipeline internals"]:::res
    RES["Dataset res_dsN<br/>results"]:::res
  end

  subgraph EDW["EDW project (BigQuery mock data)"]
    TBL["Tables client / deposits / payments<br/>columns protected by policy tags"]:::res
  end

  CI -->|"workloadIdentityUser<br/>one GitHub actor to one sa-dsN"| SA
  SA -->|"aiplatform.user<br/>(runs the job)"| RUNS
  SA -->|"objectAdmin<br/>own bucket only"| BKT
  SA -->|"dataEditor<br/>writes results"| RES
  SA -->|"viewer + jobUser<br/>+ FGR on its tags"| TBL

  U -->|"aiplatform.viewer<br/>logging.viewer"| RUNS
  U -->|"dataViewer<br/>reads results"| RES
  U -->|"viewer + jobUser<br/>+ FGR on own tags"| TBL

  U -.->|"no storage.* role<br/>no bucket access"| BKT
  U -.->|"no actAs<br/>no tokenCreator<br/>no aiplatform.user"| SA

  linkStyle 8,9 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## 2. Column access: tag matrix

Each tag grants FGR **directly** (no groups) to the person and the runtime SA of every allowed reader.

```mermaid
flowchart LR
  classDef ds fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef tag fill:#fff4e0,stroke:#c77a00,color:#5a3600

  subgraph P["Person + runtime SA"]
    direction TB
    ds2["ds2<br/>user + sa-ds2"]:::ds
    ds1["ds1<br/>user + sa-ds1"]:::ds
    ds3["ds3<br/>user + sa-ds3"]:::ds
  end

  subgraph T["Policy tags (one taxonomy per domain)"]
    direction TB
    td["deposits PII<br/>account_id, cash_bal"]:::tag
    tc["client PII<br/>full_name, tenure_years"]:::tag
    tp["payments PII<br/>payer_acct, amount"]:::tag
  end

  ds2 -->|FGR| td
  ds1 -->|FGR| td
  ds1 -->|FGR| tc
  ds1 -->|FGR| tp
  ds3 -->|FGR| tp
```

An arrow means the tag grants FGR to that person and their runtime SA. No arrow means no access (the column errors).

| | client | deposits | payments |
|---|---|---|---|
| ds1 | ✔ | ✔ | ✔ |
| ds2 | ✘ | ✔ | ✘ |
| ds3 | ✘ | ✘ | ✔ |

Reading a tagged column needs **three** things: `bigquery.jobUser` (project), `bigquery.dataViewer` (dataset), FGR (tag). Untagged columns need only the first two.

## 3. Why `actAs` and `tokenCreator` are withheld

Holding either on a runtime SA equals full access to what that SA can read (bypass reproduced, `tests/tokencreator.sh`). Both are held by nobody. `roles/owner` and `roles/editor` also carry `actAs`, so people get no basic roles.

```mermaid
flowchart LR
  classDef bad fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  classDef ok fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef n fill:#f4f4f4,stroke:#888,color:#222

  X["Person X"]:::n
  A["actAs on sa-dsN<br/>(serviceAccountUser)"]:::bad
  B["tokenCreator on sa-dsN"]:::bad
  C["Launch a pipeline as sa-dsN"]:::bad
  D["Mint a token for sa-dsN"]:::bad
  E["Read everything sa-dsN can read<br/>tags, bucket, results"]:::bad
  OK["Who may reach sa-dsN today:<br/>only the launcher (WIF actor binding)"]:::ok

  X -.->|"withheld"| A
  X -.->|"withheld"| B
  A --> C --> E
  B --> D --> E
  OK --- E
```

## 4. Permission summary

| Principal | Scope | Roles |
|---|---|---|
| **Real user dsN** | AML project | `aiplatform.viewer`, `logging.viewer`, `bigquery.jobUser` |
| | EDW datasets (3) | `bigquery.dataViewer` |
| | Own policy tags | FGR |
| | `res_dsN` | `bigquery.dataViewer` |
| | never | `aiplatform.user`, `serviceAccountUser`, `serviceAccountTokenCreator`, `storage.*`, `owner`, `editor` |
| **Runtime SA `sa-dsN`** | AML project | `aiplatform.user`, `bigquery.jobUser` |
| | EDW datasets (3) | `bigquery.dataViewer` |
| | Own policy tags | FGR |
| | Own bucket | `storage.objectAdmin` |
| | `res_dsN` | `bigquery.dataEditor` |
| **Launcher (WIF)** | on `sa-dsN` | `iam.workloadIdentityUser`, per GitHub actor |
| **Admins** | | Owner for break-glass only, no `tokenCreator` |
