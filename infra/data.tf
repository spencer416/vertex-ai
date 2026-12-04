# Mock EDW: 3 flat tables, one taxonomy (with one PII tag) per domain.
locals {
  domains = {
    client = {
      table   = "client_profile"
      tagged  = ["full_name", "tenure_years"]
      plain   = ["client_token:STRING", "segment_cd:STRING"]
      tagcols = ["full_name:STRING", "tenure_years:INT64"]
      readers = ["ds1"]
    }
    deposits = {
      table   = "account_balance"
      tagged  = ["account_id", "cash_bal"]
      plain   = ["client_token:STRING", "product_cd:STRING"]
      tagcols = ["account_id:STRING", "cash_bal:NUMERIC"]
      readers = ["ds1", "ds2"]
    }
    payments = {
      table   = "payment_txn"
      tagged  = ["payer_acct", "amount"]
      plain   = ["client_token:STRING", "channel_cd:STRING"]
      tagcols = ["payer_acct:STRING", "amount:NUMERIC"]
      readers = ["ds1", "ds3"]
    }
  }
}

resource "google_bigquery_dataset" "dom" {
  for_each      = local.domains
  project       = google_project.edw.project_id
  dataset_id    = "dom_${each.key}"
  location      = var.region
  delete_contents_on_destroy = true
  depends_on    = [google_project_service.edw]
}

resource "google_data_catalog_taxonomy" "dom" {
  for_each               = local.domains
  project                = google_project.edw.project_id
  region                 = var.region
  display_name           = "dom-${each.key}"
  activated_policy_types = ["FINE_GRAINED_ACCESS_CONTROL"]
  depends_on             = [google_project_service.edw]
}

resource "google_data_catalog_policy_tag" "pii" {
  for_each     = local.domains
  taxonomy     = google_data_catalog_taxonomy.dom[each.key].id
  display_name = "PII"
}

# DIRECT tag grants: person SA + runtime SA of every allowed reader. No groups.
locals {
  tag_grants = merge(
    merge([for d, v in local.domains : {
      for r in v.readers : "${d}-${r}-person" => { domain = d, email = google_service_account.person[r].email }
    }]...),
    merge([for d, v in local.domains : {
      for r in v.readers : "${d}-${r}-runtime" => { domain = d, email = google_service_account.runtime[r].email }
    }]...)
  )
}

resource "google_data_catalog_policy_tag_iam_member" "reader" {
  for_each   = local.tag_grants
  policy_tag = google_data_catalog_policy_tag.pii[each.value.domain].name
  role       = "roles/datacatalog.categoryFineGrainedReader"
  member     = "serviceAccount:${each.value.email}"
}

# Admin needs the same role on each tag to INSERT mock rows into tagged columns.
resource "google_data_catalog_policy_tag_iam_member" "admin_loader" {
  for_each   = local.domains
  policy_tag = google_data_catalog_policy_tag.pii[each.key].name
  role       = "roles/datacatalog.categoryFineGrainedReader"
  member     = var.admin
}

resource "google_bigquery_table" "t" {
  for_each            = local.domains
  project             = google_project.edw.project_id
  dataset_id          = google_bigquery_dataset.dom[each.key].dataset_id
  table_id            = each.value.table
  deletion_protection = false
  schema = jsonencode(concat(
    [for c in each.value.plain : { name = split(":", c)[0], type = split(":", c)[1], mode = "NULLABLE" }],
    [for c in each.value.tagcols : {
      name = split(":", c)[0], type = split(":", c)[1], mode = "NULLABLE",
      policyTags = { names = [google_data_catalog_policy_tag.pii[each.key].name] }
    }]
  ))
}

# Everyone who may touch the data gets dataViewer on all 3 datasets (tags decide columns).
resource "google_bigquery_dataset_iam_member" "viewer" {
  for_each = {
    for p in setproduct(keys(local.domains), keys(local.all_principals)) : "${p[0]}-${p[1]}" => { d = p[0], who = local.all_principals[p[1]] }
  }
  project    = google_project.edw.project_id
  dataset_id = google_bigquery_dataset.dom[each.value.d].dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${each.value.who}"
}
