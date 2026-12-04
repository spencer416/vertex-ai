# Demo: three use cases through Feature Store -> Experiments -> Model Registry -> Endpoints.
# No notebooks. Humans only view; a CI stand-in (sa-ci-launch) launches everything.
locals {
  # Feature tables: column = name:TYPE:tagdomain (tagdomain empty = untagged)
  ucs = {
    uc1 = {
      owner = "ds1", table = "uc1_features", entity = "client_token"
      cols  = ["client_token:STRING:", "segment_cd:STRING:", "feature_timestamp:TIMESTAMP:",
      "tenure_years:INT64:client", "cash_bal:FLOAT64:deposits", "avg_payment:FLOAT64:payments", "churned:INT64:client"]
      features = ["segment_cd", "tenure_years", "cash_bal", "avg_payment"]
    }
    uc2 = {
      owner = "ds2", table = "uc2_features", entity = "client_token"
      cols  = ["client_token:STRING:", "product_cd:STRING:", "feature_timestamp:TIMESTAMP:", "cash_bal:FLOAT64:deposits", "next_bal:FLOAT64:deposits"]
      features = ["product_cd", "cash_bal"]
    }
    uc3 = {
      owner = "ds3", table = "uc3_features", entity = "client_token"
      cols  = ["client_token:STRING:", "channel_cd:STRING:", "feature_timestamp:TIMESTAMP:", "amount:FLOAT64:payments", "is_anomaly:INT64:payments"]
      features = ["channel_cd", "amount"]
    }
  }
}

# ---- Identities -------------------------------------------------------------
resource "google_service_account" "feat" {
  project      = google_project.aml.project_id
  account_id   = "sa-feat"
  display_name = "Feature pipeline: reads tagged EDW, writes tagged feature tables"
  depends_on   = [google_project_service.aml]
}

resource "google_service_account" "serve" {
  for_each     = local.people
  project      = google_project.aml.project_id
  account_id   = "sa-serve-${each.key}"
  display_name = "Identity the deployed model runs as (${each.key})"
  depends_on   = [google_project_service.aml]
}

resource "google_service_account" "ci_launch" {
  project      = google_project.aml.project_id
  account_id   = "sa-ci-launch"
  display_name = "CI stand-in (plays GitHub Actions + WIF). Replace with the real launcher"
  depends_on   = [google_project_service.aml]
}

# Admin drives the CI stand-in by impersonation (demo harness only).
resource "google_service_account_iam_member" "admin_impersonates_ci" {
  count              = var.harness_impersonation ? 1 : 0
  service_account_id = google_service_account.ci_launch.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = var.admin
}

# CI launches pipelines / deploys: create permission + actAs on exactly the SAs it launches.
resource "google_project_iam_member" "ci_launch_user" {
  project = google_project.aml.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_service_account.ci_launch.email}"
}

locals {
  launchable = merge(
    { feat = google_service_account.feat.name },
    { for k, v in google_service_account.runtime : "runtime-${k}" => v.name },
    { for k, v in google_service_account.serve : "serve-${k}" => v.name },
  )
}

resource "google_service_account_iam_member" "ci_acts_as" {
  for_each           = local.launchable
  service_account_id = each.value
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.ci_launch.email}"
}

# Stand-in people are VIEW ONLY on Vertex AI (they never launch). BigQuery access as themselves.
resource "google_project_iam_member" "person_viewer" {
  for_each = google_service_account.person
  project  = google_project.aml.project_id
  role     = "roles/aiplatform.viewer"
  member   = "serviceAccount:${each.value.email}"
}

# ---- sa-feat: reads all three tags, writes the feature dataset -------------------
resource "google_project_iam_member" "feat_roles" {
  for_each = toset(["roles/aiplatform.user", "roles/bigquery.jobUser"])
  project  = google_project.aml.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.feat.email}"
}

resource "google_data_catalog_policy_tag_iam_member" "feat_reader" {
  for_each   = local.domains
  policy_tag = google_data_catalog_policy_tag.pii[each.key].name
  role       = "roles/datacatalog.categoryFineGrainedReader"
  member     = "serviceAccount:${google_service_account.feat.email}"
}

resource "google_bigquery_dataset_iam_member" "feat_src_viewer" {
  for_each   = local.domains
  project    = google_project.edw.project_id
  dataset_id = google_bigquery_dataset.dom[each.key].dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${google_service_account.feat.email}"
}

resource "google_storage_bucket" "pl_feat" {
  project                     = google_project.aml.project_id
  name                        = "${local.aml}-pl-feat"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  depends_on                  = [google_project_service.aml]
}

resource "google_storage_bucket_iam_member" "feat_rw" {
  bucket = google_storage_bucket.pl_feat.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.feat.email}"
}

# ---- Offline store: tagged feature tables in the EDW project -----------------------
resource "google_bigquery_dataset" "feat" {
  project                    = google_project.edw.project_id
  dataset_id                 = "feat_aml"
  location                   = var.region
  delete_contents_on_destroy = true
  depends_on                 = [google_project_service.edw]
}

resource "google_bigquery_dataset_iam_member" "feat_writer" {
  project    = google_project.edw.project_id
  dataset_id = google_bigquery_dataset.feat.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.feat.email}"
}

resource "google_bigquery_dataset_iam_member" "feat_readers" {
  for_each   = local.all_principals
  project    = google_project.edw.project_id
  dataset_id = google_bigquery_dataset.feat.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${each.value}"
}

resource "google_bigquery_table" "feat" {
  for_each            = local.ucs
  project             = google_project.edw.project_id
  dataset_id          = google_bigquery_dataset.feat.dataset_id
  table_id            = each.value.table
  deletion_protection = false
  schema = jsonencode([
    for c in each.value.cols : merge(
      { name = split(":", c)[0], type = split(":", c)[1], mode = "NULLABLE" },
      split(":", c)[2] == "" ? {} : { policyTags = { names = [google_data_catalog_policy_tag.pii[split(":", c)[2]].name] } }
    )
  ])
}

# ---- Feature Groups (metadata in AML) pointing at the EDW tables -------------------
resource "google_vertex_ai_feature_group" "uc" {
  for_each = local.ucs
  provider = google
  project  = google_project.aml.project_id
  name     = "fg_${each.key}"
  region   = var.region
  labels   = { usecase = each.key, owner = each.value.owner }
  big_query {
    big_query_source {
      input_uri = "bq://${google_project.edw.project_id}.${google_bigquery_dataset.feat.dataset_id}.${each.value.table}"
    }
    entity_id_columns = [each.value.entity]
  }
  depends_on = [google_project_service.aml, google_bigquery_table.feat, google_bigquery_dataset_iam_member.vertex_agent_feat]
}

resource "google_vertex_ai_feature_group_feature" "f" {
  for_each = merge([
    for uc, v in local.ucs : { for f in v.features : "${uc}-${f}" => { uc = uc, f = f } }
  ]...)
  project       = google_project.aml.project_id
  region        = var.region
  feature_group = google_vertex_ai_feature_group.uc[each.value.uc].name
  name          = each.value.f
}

# ---- Serving: artifact read for the deployed model, narrow invoker role ------------
resource "google_storage_bucket_iam_member" "serve_read" {
  for_each = local.people
  bucket   = google_storage_bucket.pl[each.key].name
  role     = "roles/storage.objectViewer"
  member   = "serviceAccount:${google_service_account.serve[each.key].email}"
}

resource "google_project_iam_custom_role" "invoker" {
  project     = google_project.aml.project_id
  role_id     = "tngEndpointInvoker"
  title       = "Endpoint invoker (predict only)"
  permissions = ["aiplatform.endpoints.predict", "aiplatform.endpoints.get"]
}

# alice and bob may call endpoints; alan may not (shows who can call, and that IAM is project-wide).
resource "google_project_iam_member" "invoker" {
  for_each = toset(["ds1", "ds2"])
  project  = google_project.aml.project_id
  role     = google_project_iam_custom_role.invoker.name
  member   = "serviceAccount:${google_service_account.person[each.key].email}"
}

# Feature Groups live in AML but point at EDW tables: the Vertex AI service agent must read the table metadata.
# No tag grant, so tagged columns stay unreadable to it.
resource "google_bigquery_dataset_iam_member" "vertex_agent_feat" {
  project    = google_project.edw.project_id
  dataset_id = google_bigquery_dataset.feat.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:service-${google_project.aml.number}@gcp-sa-aiplatform.iam.gserviceaccount.com"
}
