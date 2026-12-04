# Permissions diagrams: Vertex AI Pipelines

**Access = group membership.** People and runtime service accounts get data and view access only as members of groups. Each group is bound once to its role or policy tag. Removing a member is the revocation. Launching a pipeline is wiring (the CI identity's `actAs` on the tenant's own SA), not group access.
Renders on GitHub and in any Mermaid viewer. Yellow = group. Solid = granted. Dashed red = deliberately **not** granted.
**FGR** = `datacatalog.categoryFineGrainedReader`. Group catalogue: `end_to_end/README.md`.

## 1. Who can do what

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000

  CI["sa-ci-T<br/>GitHub Actions + WIF"]:::ext
  U["Person (tenant T)<br/>view only"]:::human
  SA["sa-run-T<br/>pipeline runs as this"]:::sa
  GT["GCP-ML-TQA-T-DS"]:::grp
  GD["GCP-DATA-DOMAIN-PII-READ"]:::grp
  GDS["GCP-DATA-DOMAIN-PII-READ-SVC"]:::grp

  subgraph TEN["ml-tqa-T (Vertex AI)"]
    RUNS["Pipeline runs<br/>status, graph, metrics, logs"]:::res
    BKT["Bucket pl-T<br/>pipeline internals"]:::res
    RES["Dataset res_T<br/>results, created WITH tags"]:::res
  end
  subgraph EDW["edw-tqa"]
    TBL["Domain tables<br/>columns protected by policy tags"]:::res
  end

  CI -->|"wiring: create pipeline,<br/>actAs sa-run-T only"| SA
  SA -->|"wiring: aiplatform.user,<br/>objectAdmin own bucket, dataEditor res_T"| RUNS
  SA -->|"member"| GDS
  GDS -->|"bound once: FGR + dataViewer"| TBL
  U -->|"member"| GT
  GT -->|"bound once: aiplatform.viewer,<br/>logging.viewer, dataViewer res_T"| RUNS
  U -->|"member"| GD
  GD -->|"bound once: FGR + dataViewer"| TBL
  U -.->|"no storage.*"| BKT
  U -.->|"no actAs, no tokenCreator,<br/>no aiplatform.user"| SA

  linkStyle 8,9 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## 2. Column access: groups on policy tags

Each PII tag is bound once to two groups: people and service accounts. Membership decides who reads the column.

```mermaid
flowchart LR
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000
  classDef tag fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef m fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66

  subgraph M["Members (sandbox stand-ins)"]
    direction TB
    ds1["ds1: user-alice + sa-ds1"]:::m
    ds2["ds2: user-bob + sa-ds2"]:::m
    ds3["ds3: user-alan + sa-ds3"]:::m
  end
  subgraph G["Groups (people / -SVC)"]
    direction TB
    gc["GCP-DATA-CLIENT-PII-READ"]:::grp
    gd["GCP-DATA-DEPOSITS-PII-READ"]:::grp
    gp["GCP-DATA-PAYMENTS-PII-READ"]:::grp
  end
  subgraph T["Policy tags"]
    direction TB
    tc["client PII"]:::tag
    td["deposits PII"]:::tag
    tp["payments PII"]:::tag
  end

  ds1 --> gc
  ds1 --> gd
  ds1 --> gp
  ds2 --> gd
  ds3 --> gp
  gc -->|"FGR, once"| tc
  gd -->|"FGR, once"| td
  gp -->|"FGR, once"| tp
```

| Member of | client | deposits | payments |
|---|---|---|---|
| ds1 | ✔ | ✔ | ✔ |
| ds2 | ✘ | ✔ | ✘ |
| ds3 | ✘ | ✘ | ✔ |

Reading a tagged column needs `bigquery.jobUser` (project), `bigquery.dataViewer` (dataset) and FGR (tag). The data group carries dataViewer and FGR, so **removing the member denies the whole table** (revocation tests R1, R8). In the sandbox, a direct binding on the tag stands in for membership.

## 3. Removal = revocation

```mermaid
sequenceDiagram
  autonumber
  participant IGA as Access request tool
  participant AD as Active Directory
  participant CI as Cloud Identity
  participant IAM as GCP IAM
  participant BQ as BigQuery
  IGA->>AD: remove person or SA from GCP-DATA-DEPOSITS-PII-READ(-SVC)
  AD->>CI: sync (up to ~1 h)
  CI->>IAM: membership change propagates (minutes, measured)
  BQ-->>BQ: next query on a tagged column: Access Denied
  Note over BQ: also denied: tagged derived tables (feat_T, res_T)<br/>not covered: untagged copies (blocked by CI rule)
```

## 4. Why `actAs` and `tokenCreator` are withheld

Holding either on a runtime SA equals full access to what that SA can read (reproduced, `tests/tokencreator.sh`). It would also **bypass group removal**: a person removed from the data groups could still read through the SA. Nobody holds them; `owner` and `editor` carry `actAs`, so people get no basic roles.

```mermaid
flowchart LR
  classDef bad fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  classDef ok fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef n fill:#f4f4f4,stroke:#888,color:#222

  X["Person X<br/>(even after group removal)"]:::n
  A["actAs on sa-run-T"]:::bad
  B["tokenCreator on sa-run-T"]:::bad
  E["Read everything sa-run-T can read"]:::bad
  OK["Only sa-ci-T reaches sa-run-T<br/>(WIF, wiring)"]:::ok

  X -.->|"withheld"| A
  X -.->|"withheld"| B
  A --> E
  B --> E
  OK --- E
```

## 5. Permission summary

| Principal | Access from | Scope | Roles |
|---|---|---|---|
| Person (tenant T) | `GCP-ML-TQA-T-DS` | `ml-tqa-T` | `aiplatform.viewer`, `logging.viewer`, `bigquery.jobUser`; `dataViewer` on `res_T` |
| | `GCP-DATA-<DOMAIN>-PII-READ` | EDW | FGR on the tag, `dataViewer` on the domain datasets |
| | never | | `aiplatform.user`, `serviceAccountUser`, `serviceAccountTokenCreator`, `storage.*`, `owner`, `editor` |
| `sa-run-T` | `GCP-DATA-<DOMAIN>-PII-READ-SVC` | EDW | FGR on the tag, `dataViewer` |
| | wiring (once) | `ml-tqa-T` | `aiplatform.user`, `bigquery.jobUser`, `objectAdmin` own bucket, `dataEditor` `res_T` |
| `sa-ci-T` | wiring (once) | `sa-run-T` | `workloadIdentityUser` (GitHub repo and environment), `serviceAccountUser`; `aiplatform.user` |
| Admins | `GCP-MLP-BREAKGLASS` via PAM | | Time-boxed, alerted. No standing `tokenCreator` |
