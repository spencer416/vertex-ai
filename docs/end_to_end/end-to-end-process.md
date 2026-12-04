# End to end: data scientist process (TQA to production)

Top to bottom. **Humans explore and review in TQA. Nothing a human does ever touches production.** Production is fully automated: no notebooks, no console runs, no person with access to data. See `README.md` for the TQA vs Prod rules and identities.

Legend: blue = human, purple = automation (CI, Terraform), orange = service account at work, green = Vertex AI / BigQuery resource, red = approval gate, pink = production.

```mermaid
flowchart TB
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef auto fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef gate fill:#ffe9e9,stroke:#d12f2f,color:#6b1111
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038

  subgraph S0["0  Onboarding (automated)"]
    REQ["Data scientist files an access request<br/>data, purpose, tags needed"]:::human
    A0{"Data owner approves"}:::gate
    PROV["Automation provisions from one mapping file<br/>runtime SA sa-dsN, bucket pl-dsN, dataset res-dsN,<br/>tag grants, notebook wb-dsN, WIF actor binding"]:::auto
    REQ --> A0 --> PROV
  end

  subgraph S1["1  Explore in TQA (notebook)"]
    NB["Workbench notebook wb-dsN<br/>private network, no internet<br/>person signs in with their own account<br/>BigQuery runs as the person, not the VM"]:::human
    GITP["Code, pipeline and manifest leave through<br/>an approved private path into a GitHub branch"]:::human
    NB --> GITP
  end

  subgraph S2["2  Code review (GitHub, automated checks)"]
    PR["Pull request"]:::human
    CHK["CI checks: tag lineage of every output column,<br/>no escalation, image pinned by digest"]:::auto
    A2{"CODEOWNERS and data owner review"}:::gate
    MERGE["Merge to main"]:::auto
    PR --> CHK --> A2 --> MERGE
  end

  subgraph S3["3  Run in TQA (launched by automation, never by the person)"]
    DISP["Run request: workflow_dispatch<br/>GitHub actor maps to sa-dsN through WIF"]:::auto
    FEAT["Feature pipeline as sa-feat<br/>writes tagged feature table"]:::sa
    TRAIN["Training pipeline as sa-dsN<br/>reads features, trains"]:::sa
    EXP["Experiments<br/>params and metrics"]:::res
    REG["Model Registry<br/>new version, label data_tags"]:::res
    TEP["Optional TQA test endpoint<br/>deployed by CI as sa-serve-dsN"]:::res
    DISP --> FEAT --> TRAIN
    TRAIN --> EXP
    TRAIN --> REG
    REG --> TEP
  end

  subgraph S4["4  Review results (view only)"]
    VIEW["Data scientist reads run status, metrics, logs<br/>and results dataset res-dsN<br/>analysis in the notebook"]:::human
  end

  subgraph S5["5  Promotion gate"]
    PRQ["Promotion request<br/>model version, image digest, change ticket"]:::human
    A5{"Approvals: data owner,<br/>model risk, change management"}:::gate
    CHKP["CI checks: owner holds every tag in data_tags,<br/>digest signed, release manifest written"]:::auto
    PRQ --> A5 --> CHKP
  end

  subgraph S6["6  Production (fully automated, no humans, no notebooks)"]
    PULL["Prod CI pulls the approved release manifest<br/>sa-promote copies model and image by digest"]:::prod
    RUN["Scheduled or event run by CI<br/>feature then scoring pipelines as sa-prod-run"]:::prod
    SERVE["Batch scores or private endpoint<br/>as sa-prod-serve"]:::prod
    OUT["Outputs to the prod results dataset<br/>and downstream systems"]:::prod
    MON["Monitoring, logs, audit<br/>alerts to platform on-call"]:::prod
    PULL --> RUN --> SERVE --> OUT --> MON
    MON -.->|"rollback: CI moves the alias back"| RUN
  end

  DSEND["Data scientist sees approved metrics and reports only<br/>no prod data, no console, no notebooks"]:::human

  PROV --> NB
  GITP --> PR
  MERGE --> DISP
  EXP --> VIEW
  REG --> VIEW
  VIEW -.->|"iterate"| NB
  VIEW -->|"good model"| PRQ
  CHKP --> PULL
  MON --> DSEND
```

## Who does what at each stage

| Stage | Environment | Who acts | Identity | Gate | What the person can do |
|---|---|---|---|---|---|
| 0 Onboarding | both | automation | Terraform / CI | data owner | request only |
| 1 Explore | **TQA only** | person in notebook | **the person's own login** (VM SA `sa-nb-dsN` has no data access) | none | query allowed data as themselves, write code. No internet, no launch, no buckets, no tokens |
| 2 Review | GitHub | person, CI | CI | CODEOWNERS and data owner | open PR. Cannot merge to `main` alone |
| 3 Run | TQA | CI | `sa-feat`, `sa-dsN`, `sa-serve-dsN` | actor to SA binding | trigger via the workflow. Cannot act as the SA |
| 4 Review results | TQA | person | viewer roles | none | view runs, metrics, `res-dsN` |
| 5 Promotion | TQA to Prod | person asks, approvers decide | CI | **3 approvals** | request only |
| 6 Production | **Prod only** | automation | `sa-promote`, `sa-prod-run`, `sa-prod-serve` | protected prod environment | nothing in prod. Approved reports only |

## Why production looks different
- **No humans.** No person holds a role on prod data, buckets, Vertex AI or BigQuery. Break-glass only, logged.
- **No notebooks.** The Workbench API is not enabled in prod projects, and notebook creation is denied by policy.
- **Code from `main` only.** Images pinned by digest. Nothing is built or edited in prod.
- **Prod pulls.** TQA never pushes into prod. A prod-side job pulls what was approved.
- **No shared identity.** No TQA identity holds any prod role (and ideally prod sits in a separate org).
