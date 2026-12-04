# Vertex AI pipeline isolation test (GCP)

Test environment and evidence for isolating Vertex AI Pipelines per person: policy-tag column access granted directly, a runtime service account per person, `actAs` only on the owner's SA, per-person buckets, and launch from outside (CI/portal).

| Path | What |
|---|---|
| **`docs/architecture/secure-ml-platform-design.md`** | **Architecture and operations design: access = group membership (removal = revocation, measured), tenancy, VPC-SC, network, duties, operations runbooks, automation security, verification plan** |
| `docs/environment.md` | What is set up (start here) |
| `docs/permissions-diagram.md` | Diagrams: who can do what, tag matrix, withheld `actAs`/`tokenCreator` |
| `docs/permissions-diagram.txt` | Same diagrams as plain text |
| `docs/components-test-plan.md` | Plan for Feature Store, Model Registry, Endpoints, Notebooks, Experiments (and where the Feature Store lives) |
| `docs/end_to_end/` | End-to-end data scientist process (vertical Mermaid + text), TQA vs Prod rules, demo plan, and per-component permission diagrams (`feature_store/`, `model_registry/`, `model_endpoints/`, `notebooks/`, `experiments/`) |
| `docs/policy-report.md` | Setup table, test results, findings, corporate migration checklist |
| `docs/colleague-test-plan.md` | Permissions to set and test cases for real users |
| `docs/test-plan-v2.md` | Scope and tag matrix |
| `demo/` | Demo: 3 use cases, feature / training pipelines, deploy, access checks, results report (`demo.py`, `checks.py`, `report.py`) |
| `docs/end_to_end/test-results.md` | Component test results (per-component files in each folder) |
| `infra/` | Terraform: folder, 2 projects, SAs, buckets, taxonomies, tags, grants, real-user support |
| `infra/folder-policies/` | Draft org and deny policies (unapplied, deny permission names unverified) |
| `data/load.sh` | Generates mock rows inside BigQuery |
| `tests/` | `run_all.sh` (access checks), `pipeline/probe.py` (real pipeline probe), `tokencreator.sh` (bypass test), `revocation/` (removal from groups = revocation: timing and gaps) |

## Use
Identifiers (org, billing, folder, emails) are replaced by placeholders. Provide your own:

```
cd infra
cat > terraform.tfvars <<'EOF2'
parent_folder   = "folders/<YOUR_FOLDER_ID>"      # folder where you may create folders and projects
admin           = "user:you@example.com"
billing_account = "<YOUR_BILLING_ACCOUNT_ID>"     # you need Billing Account User on it
# real_users    = { "a@example.com" = "ds1", "b@example.com" = "ds2" }
EOF2
terraform init && terraform apply
bash ../data/load.sh tng-edw-tqa-<suffix>          # suffix variable, default "mlt"
```
`tfvars` and state are gitignored. Project IDs are global: change `suffix` if taken. Mock data only.
