# Real users (e.g. the colleague's test accounts): VIEW-ONLY. They never launch, never act as an SA, never touch buckets.
variable "real_users" {
  description = "email => ds1|ds2|ds3 (which runtime SA / tag set the user is mapped to)"
  type        = map(string)
  default     = {}
}

locals {
  ru_roles = ["roles/aiplatform.viewer", "roles/logging.viewer", "roles/bigquery.jobUser"]
  ru_tag_grants = merge([
    for e, d in var.real_users : {
      for dom, v in local.domains : "${dom}-${e}" => { domain = dom, email = e } if contains(v.readers, d)
    }
  ]...)
}

resource "google_project_iam_member" "ru" {
  for_each = { for p in setproduct(keys(var.real_users), local.ru_roles) : "${p[0]}-${p[1]}" => { e = p[0], r = p[1] } }
  project  = google_project.aml.project_id
  role     = each.value.r
  member   = "user:${each.value.e}"
}

# Table read on every domain; the policy tags below decide which columns they actually get.
resource "google_bigquery_dataset_iam_member" "ru_viewer" {
  for_each   = { for p in setproduct(keys(var.real_users), keys(local.domains)) : "${p[0]}-${p[1]}" => { e = p[0], d = p[1] } }
  project    = google_project.edw.project_id
  dataset_id = google_bigquery_dataset.dom[each.value.d].dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "user:${each.value.e}"
}

resource "google_data_catalog_policy_tag_iam_member" "ru_reader" {
  for_each   = local.ru_tag_grants
  policy_tag = google_data_catalog_policy_tag.pii[each.value.domain].name
  role       = "roles/datacatalog.categoryFineGrainedReader"
  member     = "user:${each.value.email}"
}

# Results delivery: runtime SA writes, the mapped user reads. Users never need the bucket.
resource "google_bigquery_dataset" "res" {
  for_each                   = local.people
  project                    = google_project.aml.project_id
  dataset_id                 = "res_${each.key}"
  location                   = var.region
  delete_contents_on_destroy = true
  depends_on                 = [google_project_service.aml]
}

resource "google_bigquery_dataset_iam_member" "res_writer" {
  for_each   = local.people
  project    = google_project.aml.project_id
  dataset_id = google_bigquery_dataset.res[each.key].dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.runtime[each.key].email}"
}

resource "google_bigquery_dataset_iam_member" "res_reader" {
  for_each   = var.real_users
  project    = google_project.aml.project_id
  dataset_id = google_bigquery_dataset.res[each.value].dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "user:${each.key}"
}
