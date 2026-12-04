# GCP MLOps Platform: Design Context

Context file for Claude Code. It gathers the design decisions, constraints and open questions from earlier discussions about Tangerine's GCP data and ML platform. Use it as background when writing Terraform, scripts, GitHub Actions workflows or portal code for this project.

> **Status:** This is design notes, not an approved architecture. Project names, group names and service account names are placeholders (for example `tng-ml-qa`, `sa-alice`, `ds-humans@`). Check the current GCP docs before relying on any IAM detail.

---

## 1. Who and what

- **Owner:** Spencer, Principal AI Platform Engineer at Tangerine (Scotiabank). The platform team builds the tooling.
- **Goal:** A self-service MLOps portal on GCP covering BigQuery, Vertex AI Workbench and Vertex AI Pipelines, with strict column-level access control, suited to a regulated bank (OSFI E-23 takes effect May 1, 2027).
- **Stakeholders:**
  - **Cloud team:** applies IAM and org changes. Much of its knowledge sits with one key person. It objects to adding service accounts to Google groups because it sees an org-wide privilege risk.
  - **AI / data science team:** does not want service-account access granted at the application level. Complains that synthetic data isn't good enough.
  - **Platform team (Spencer):** does **not** want to own or control service-account privileges.
  - **Data owners:** approve access.

## 2. Current environment (facts)

- GCP has separate **dev, TQA and prod projects** inside **one organization and one Cloud Identity tenant**. They are not isolated environments. The cloud team says there is no "promotion" to prod.
- **ServiceNow writes group membership directly to Google groups** (Cloud Identity). There is no AD group in between for these. Keep these groups out of GCDS sync and avoid nested groups.
- A ServiceNow access request is basically a free-text email form. A person works out the approvers, routes the approvals, and then adds the user to the group by hand.
- The EDW source tables already have **policy tags** (a taxonomy with domain, sub-domain and leaf tags).
- Spencer's previous employer (RBC) used separate AWS accounts per environment (br20/br21), each behind its own Azure SSO login. He uses this as his reference model.

## 3. BigQuery access model (settled)

A user needs **all three** of these to read a tagged column:

| Need | Role | Scope |
|---|---|---|
| Run queries | `roles/bigquery.jobUser` | Project |
| Read the table | `roles/bigquery.dataViewer` | Dataset or table |
| Read tagged columns | `roles/datacatalog.categoryFineGrainedReader` | Policy tag (granted to a **group**) |

- Policy tags are attached to **columns**. Groups get Fine-Grained Reader **on the tags**. Groups are not "added to columns."
- A grant on a parent tag cascades to its child tags.
- The taxonomy must have `activatedPolicyTypes: FINE_GRAINED_ACCESS_CONTROL`, or nothing is enforced.
- `roles/bigquery.maskedReader` on a data policy gives masked values instead of an error.
- Grant to groups rather than individual users. This avoids the IAM policy limit of 1,500 principals and makes offboarding and audits easier.
- Removing someone from a group blocks new reads only after propagation, and removals propagate more slowly than additions. It does not touch data already copied out. Also check for other routes to the same access: other groups, direct grants, custom roles, and `serviceAccountUser` on a service account that has access.
- **New tables don't inherit policy tags.** You can't set policy tags in SQL DDL, so a CTAS output is unprotected by default. Create the tagged table first, then `INSERT … SELECT`.
- Authorized views run with the view's own access, so review them separately. Derived values can't be exposed safely through authorized views. Use dynamic data masking or approved declassified tables instead. `COUNT()` outputs can be tagged. Consider aggregation-threshold analysis rules.

### Planned CI check: policy-tag inheritance
The user pastes SQL into the portal. CI then:
1. Parses column lineage with **sqlglot**.
2. Fetches the source schemas with `tables.get`, including the policy tags.
3. Cross-checks the result with a BigQuery **dry run**.
4. Verifies that every output column carries its source column's policy tag. Compare tags by **path**, not by ID, because IDs differ across projects and taxonomies.
5. Creates the tagged output table first, then runs `INSERT … SELECT`.

## 4. Environment design

### Target
- **Prod:** no human console logins. The portal is the only way in. Pipelines run automatically, and users have no access to prod data.
- **TQA:** acts as an R&D environment with synthetic data. When discovery needs real data, copy prod data into a **time-boxed, project-level BigQuery** sandbox for a few weeks, then shut that project down.
- **Workbench** in TQA uses **end-user credentials**, so users query as themselves with their own policy-tag groups.

### Isolation concern (open)
TQA and prod groups live in the same org. A TQA user or service account wrongly added to a prod group could run Vertex AI against prod data.
- **Preferred direction:** separate Cloud Identity accounts and orgs per environment (for example `tqa.company.com` and `prod.company.com`), each federated to Entra ID through its own enterprise app, with domain-restricted sharing. This mirrors RBC's separate AWS accounts.
- **Lighter option:** create a new org for TQA/R&D only, and leave prod and the EDW in the existing org.
- Keep guardrail administration (VPC-SC, deny policies, org policies) separate from day-to-day operations by running it through a dedicated foundation pipeline.
- A prod-side runner **pulls** requests submitted through the portal. The portal does not push into prod.

## 5. Vertex AI Pipelines: launch and identity

Key facts:
- A Vertex AI pipeline **can't run as the user.** It runs as the service account you set. If you set none, it runs as the Compute Engine default service account. Always set `service_account`, and strip the default compute service account's broad access.
- Anyone who can launch their own code as a service account effectively has all of that service account's access. Control both **who can launch** and **what code runs**.

### Latest direction (Dec 2026): GitHub Actions launches pipelines
- Pipelines are started **only by automation through GitHub Actions** (`workflow_dispatch` on `main`).
- Users can **see** runs, the pipeline graph, parameters, metrics and logs. They have **no access to the pipeline's GCS bucket**.
- A **service account per user** (`sa-<user>`) that is added to the same groups as the user is acceptable.

**Two projects:**
- **Workspace project:** Workbench and BigQuery. Users work as themselves here.
- **Runtime project:** Vertex AI Pipelines, the GCS buckets and the pipeline service accounts.

**GitHub → GCP (Workload Identity Federation):**
- Attribute mapping: `google.subject=assertion.sub, attribute.actor=assertion.actor, attribute.repository=assertion.repository, attribute.ref=assertion.ref`
- Attribute condition (required): `assertion.repository=='<org>/ml-pipelines' && assertion.ref=='refs/heads/main'`
- On each `sa-<user>`, grant `roles/iam.workloadIdentityUser` to `principalSet://iam.googleapis.com/projects/NUM/locations/global/workloadIdentityPools/github/attribute.actor/<gh-username>`. GitHub's `actor` claim then decides which service account a run can impersonate.
- This is only as trustworthy as the mapping from GitHub accounts to corporate identities. GitHub Enterprise Managed Users makes that mapping reliable.

**Per-user service account `sa-<user>` (runtime project):**

| Scope | Role |
|---|---|
| Runtime project | `roles/aiplatform.user` |
| `sa-<user>` itself | `roles/iam.serviceAccountUser` |
| Runtime project | `roles/bigquery.jobUser` |
| Source datasets | `roles/bigquery.dataViewer` |
| Policy tags | Membership in the same groups as the user |
| Output dataset | `roles/bigquery.dataEditor` |
| `gs://pl-<user>` only | `roles/storage.objectAdmin` (bucket level) |
| Artifact Registry repo | `roles/artifactregistry.reader` |

**Human user in the runtime project:**
- **Grant:** `roles/aiplatform.viewer` and `roles/logging.viewer`
- **Never grant:** `roles/aiplatform.user`, `iam.serviceAccountUser` or `serviceAccountTokenCreator` on any service account, any `storage.*` role, Editor or Owner, or `notebooks.runner`/admin
- **IAM deny policy** on the runtime project: deny `storage.googleapis.com/objects.*` to a **humans-only** group (`principalSet://goog/group/ds-humans@…`). Confirm against the list of permissions that deny policies support.

**Repo and org guardrails:**
- Protect `main`, require PR review, and make the platform team CODEOWNERS of the workflows and pipeline code.
- Pin pipeline templates and container images **by digest** in Artifact Registry. Don't allow parameters that take free-form code or SQL.
- Org policies: disable service-account key creation, enforce uniform bucket-level access and public access prevention, and remove the default Editor grant from the compute service account.
- Put a VPC Service Controls perimeter around the workspace and runtime projects.
- Use BigQuery and GCS Data Access audit logs as evidence. These also support OSFI E-23.

**Traps:**
1. **Shared bucket = leak.** One bucket per user, because a shared bucket lets one user's pipeline read artifacts built from another user's restricted columns.
2. **The deny group must not contain service accounts.** If it does, `sa-<user>` gets blocked too.
3. **Group drift.** When ServiceNow removes a user from a group, the same ticket must remove `sa-<user>` too.
4. **Logs and metrics are visible to users.** Never print or log data rows.

## 6. Options considered earlier (for reference)

- **Service account per pipeline** (decided in Nov 2026 for prod). Grant Fine-Grained Reader **directly on the policy tags** instead of through groups, which sidesteps the cloud team's objection. The portal enforces one rule: a user can trigger a pipeline only if the user's groups cover every tag that the pipeline's service account can read. A manifest declares each pipeline's columns, and a CI "no-escalation" check compares them against the owner's QA access.
- **Service account per user** that copies the user's groups (the Dec 2026 direction above). It is simpler for users, but it can drift and multiply, and it runs into the cloud team's objection to service accounts in groups.
- **Two-level groups:** a people group written by ServiceNow, nested inside a Terraform-managed access group that also holds the service account. Fine-Grained Reader goes only to the access group. This was set aside because nested groups are being avoided.
- **Prod-only pipelines:** data scientists get no prod data and don't run pipelines in QA. They evaluate models through prod inference results, metrics, masked tables and a separate review endpoint. QA test runs are automated in CI.
- **Promotion model:** a pipeline validated in QA has its Docker image promoted to prod after the change request is fully approved. The cloud team currently disputes that "promotion" exists.
- **Governance split:** the platform team builds the tooling, data owners approve, and the cloud team applies IAM changes through a Git PR repo.

## 7. Open questions

1. Which service account model for prod: per pipeline (direct tag grants) or per user (in groups)?
2. Does TQA hold only synthetic data, or time-boxed copies of prod data?
3. Who owns the promotion pipeline from TQA to prod?
4. Separate orgs per environment, or only a new org for TQA/R&D?
5. How does a ServiceNow removal reliably remove the user's service account as well?
6. Do data scientists need some Vertex AI calls from notebooks (Gemini, experiment tracking)? If so, use a custom role, not `aiplatform.user`.
7. Is GitHub Enterprise Managed Users available, so that `actor` maps reliably to corporate identity?

## 8. Constraints for any code

- Use Terraform for IAM, groups (`google_cloud_identity_group`), deny policies and org policies where possible.
- `gcloud` can't bind IAM at the policy-tag level. Use the Data Catalog / Dataplex REST API (`setIamPolicy` on the tag) or Terraform.
- No service-account keys, ever. Use Workload Identity Federation.
- No human access to prod data. All prod runs go through automation.
- Keep BigQuery limits in mind: 1,500 principals per IAM policy, 10,000 columns per table, 1,000 tables per query.
