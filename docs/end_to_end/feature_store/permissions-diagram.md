# Feature Store (offline only): permissions, TQA and Prod

**Access = group membership.** Feature tables live in EDW (`feat_<tenant>`) and are **created with the source tags**, so the same data groups that control the source tables control the features. Removing a person or SA from a data group removes access to the source **and** to every tagged feature built from it (tests FS3, R3). Feature Groups (metadata) live in the tenant project.
Yellow = group (membership = access, bound once). Solid = granted. Dashed red = not granted.

## TQA

```mermaid
flowchart LR
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef res fill:#eaf7ee,stroke:#2e8b57,color:#12452a
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000
  classDef ext fill:#f3e9ff,stroke:#7a3fc7,color:#3a1566

  P["Person (tenant T)"]:::human
  RUN["sa-run-T<br/>feature + training pipelines"]:::sa
  CI["sa-ci-T via GitHub WIF<br/>(wiring: launch, actAs)"]:::ext
  VAG["Vertex AI service agent"]:::sa

  GD["GCP-DATA-DOMAIN-PII-READ<br/>(people)"]:::grp
  GDS["GCP-DATA-DOMAIN-PII-READ-SVC<br/>(tenant SAs)"]:::grp
  GT["GCP-ML-TQA-T-DS"]:::grp

  subgraph EDW["edw-tqa"]
    SRC["Source tables<br/>tagged columns"]:::res
    FT["feat_T tables<br/>created WITH source tags<br/>filled by INSERT SELECT"]:::res
  end
  subgraph TEN["ml-tqa-T"]
    FG["Feature Groups<br/>point at feat_T"]:::res
  end

  P -->|"member"| GD
  P -->|"member"| GT
  RUN -->|"member"| GDS
  GD -->|"bound once: FGR on tag + dataViewer"| SRC
  GD -->|"same tags apply"| FT
  GDS -->|"bound once: FGR on tag + dataViewer"| SRC
  GDS -->|"same tags apply"| FT
  RUN -->|"wiring: dataEditor on feat_T"| FT
  CI -->|"wiring: create pipeline, actAs sa-run-T"| RUN
  GT -->|"bound once: aiplatform.viewer"| FG
  VAG -->|"wiring: dataViewer on feat_T (metadata only, no tags)"| FT
  P -.->|"no create or update of Feature Groups,<br/>no write to feat_T"| FG

  linkStyle 11 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Production (no humans)

```mermaid
flowchart LR
  classDef sa fill:#fff4e0,stroke:#c77a00,color:#5a3600
  classDef prod fill:#fde8f3,stroke:#b0307a,color:#5a1038
  classDef grp fill:#fffbd6,stroke:#b59f00,color:#4a4000
  classDef human fill:#e8f1ff,stroke:#2b5fc7,color:#0b2a66

  PR["sa-prod-run-T<br/>scheduled by prod CI"]:::sa
  GP["PROD GCP-DATA-DOMAIN-PII-READ-SVC"]:::grp
  H["Any person"]:::human
  SRCP["edw-prod source tables"]:::prod
  FTP["feat_T (prod), tagged"]:::prod

  PR -->|"member"| GP
  GP -->|"bound once: FGR + dataViewer"| SRCP
  GP -->|"same tags"| FTP
  PR -->|"wiring: dataEditor feat_T"| FTP
  H -.->|"no prod data group exists for people"| FTP

  linkStyle 4 stroke:#d12f2f,stroke-width:2px,stroke-dasharray:5 4
```

## Group bindings (set once) and what removal does

| Group or wiring | Bound to | Remove a member → |
|---|---|---|
| `GCP-DATA-<DOMAIN>-PII-READ` | FGR on the domain tag; `dataViewer` on the source and `feat_*` datasets | Person can no longer read source or feature columns with that tag |
| `GCP-DATA-<DOMAIN>-PII-READ-SVC` | same | Tenant pipelines fail at the first tagged read (FS4x) |
| `GCP-ML-TQA-<T>-DS` | `aiplatform.viewer` on `ml-tqa-T` | Feature Group metadata hidden |
| Wiring `sa-run-T` | `dataEditor` on `feat_T` | n/a (removed with the tenant) |
| Wiring Vertex AI service agent | `dataViewer` on `feat_*` (metadata; no tag) | n/a |

Rules: never CTAS from tagged sources (tags lost, FS2; untagged copy escapes revocation, R4). Feature column types `FLOAT64`/`INT64`, not `NUMERIC`.

## Tests
FS1–FS10 and FS4x: results in `test-results.md`. Revocation of feature access: R3 in `../../architecture/secure-ml-platform-design.md` section 3.
