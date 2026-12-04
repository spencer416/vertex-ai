# Notebooks (Vertex AI Workbench): permissions, TQA only

**Access = group membership, used as the user.** The person signs in inside the notebook, so every query runs **as the person** and is limited by their own data groups. The instance SA (`sa-nb-<person>`) is only the VM's identity and has **no data access**. Removing the person from `GCP-ML-TQA-T-DS` takes away the notebook; removing them from a data group takes away that data, inside the notebook too.
**No outside network:** private subnet, no external IP, no NAT, Google APIs only (`restricted.googleapis.com`), packages from Artifact Registry. **Production has no notebooks.**
Yellow = group (membership = access, bound once). Solid = granted. Dashed red = not granted.

## TQA

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566
  classDef bad fill:#ffe9e9,stroke:#d12f2f,color:#6b1111

  PLAT["Platform automation<br/>creates the instance only, sets no IAM"]:::ext
  P["Person (tenant T)<br/>signs in with own account"]:::human
  NB["sa-nb-person<br/>VM identity only"]:::sa
  GT["GCP-ML-TQA-T-DS"]:::grp
  GD["GCP-DATA-DOMAIN-PII-READ"]:::grp
  X["Public internet"]:::bad

  subgraph TEN["ml-tqa-T"]
    INS["Workbench instance<br/>single user, no external IP"]:::res
    AR["Artifact Registry<br/>approved packages"]:::res
  end
  subgraph EDW["edw-tqa"]
    TBL["Tagged tables, feat_*"]:::res
  end

  PLAT -->|"creates"| INS
  INS -->|"VM runs as"| NB
  P -->|"member"| GT
  GT -->|"bound once: notebooks.runner"| INS
  P -->|"member"| GD
  GD -->|"bound once: FGR + dataViewer<br/>queries run AS THE PERSON"| TBL
  NB -->|"wiring: artifactregistry.reader, logWriter"| AR
  NB -.->|"no BigQuery, no tags"| TBL
  INS -.->|"no route"| X

  linkStyle 7,8 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Production: none

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038
  H["Any person or automation"]:::human
  P["Prod projects<br/>Workbench API not enabled"]:::prod
  H -.->|"no notebook, ever"| P
  linkStyle 0 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Group bindings (set once) and what removal does

| Group or wiring | Bound to | Remove a member → |
|---|---|---|
| `GCP-ML-TQA-<T>-DS` | `notebooks.runner` (+ single-user instance) | Cannot open the notebook |
| `GCP-DATA-<DOMAIN>-PII-READ` | FGR + `dataViewer` | That data is denied inside the notebook too (queries run as the person) |
| Wiring `sa-nb-<person>` | `logging.logWriter`, `artifactregistry.reader` | n/a. Holds **no** BigQuery role, tag or storage role |

**Network:** Private Google Access via `restricted.googleapis.com`; egress firewall deny; org policy `compute.vmExternalIpAccess` deny; downloads and root access disabled. Copies to another Google project are stopped by VPC-SC, not by the network.

## Tests (design only; not in the demo)
| ID | Test | Expected |
|---|---|---|
| NB1 | User creates an instance or picks an SA | Denied |
| NB3 | Another person opens the instance | Denied (single user) |
| NB4 | Before sign-in, BigQuery from the notebook | Fails (VM SA has no data) |
| NB4a | After sign-in, tagged queries | Per the person's data groups |
| NB4c | Person removed from a data group, query again in the open notebook | Denied after sync + propagation |
| NB5–NB7 | Launch, list buckets, mint tokens | Denied |
| NB-N1–N5 | External IP, curl internet / PyPI, Google APIs, pip via AR, git clone GitHub | None / fail / work / AR only / fail |
| NB-N6 | Copy data to another project's bucket | Blocked by VPC-SC (record) |
| NB-P1/P2 | Workbench in prod | Denied / API not enabled |
