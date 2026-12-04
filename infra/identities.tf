# Stand-in people (user-*) and their pipeline runtime SAs (sa-ds*).
locals {
  people = {
    ds1 = { person = "user-alice", runtime = "sa-ds1" }
    ds2 = { person = "user-bob", runtime = "sa-ds2" }
    ds3 = { person = "user-alan", runtime = "sa-ds3" }
  }
}

resource "google_service_account" "person" {
  for_each     = local.people
  project      = google_project.aml.project_id
  account_id   = each.value.person
  display_name = "Stand-in human for ${each.key}"
  depends_on   = [google_project_service.aml]
}

resource "google_service_account" "runtime" {
  for_each     = local.people
  project      = google_project.aml.project_id
  account_id   = each.value.runtime
  display_name = "Pipeline runtime SA for ${each.key}"
  depends_on   = [google_project_service.aml]
}

# Admin can act as each stand-in person via impersonation (no keys).
variable "harness_impersonation" {
  description = "TEST HARNESS ONLY: admin may impersonate stand-in people and runtime SAs. Keep false for real-user tests."
  default     = false
}
variable "persons_can_launch" {
  description = "Stand-in people hold aiplatform.user + actAs on own SA (direct launch). Target design: false (launch via CI/portal)."
  default     = false
}

resource "google_service_account_iam_member" "admin_impersonates_person" {
  for_each           = var.harness_impersonation ? local.people : {}
  service_account_id = google_service_account.person[each.key].name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = var.admin
}

# TEST HARNESS ONLY: admin may also impersonate the runtime SAs to run the access tests.
# Remove for corporate rollout (humans must never hold tokenCreator on runtime SAs).
resource "google_service_account_iam_member" "admin_impersonates_runtime" {
  for_each           = var.harness_impersonation ? local.people : {}
  service_account_id = google_service_account.runtime[each.key].name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = var.admin
}

# Gate 2: each person may actAs ONLY their own runtime SA.
resource "google_service_account_iam_member" "person_acts_as_own_runtime" {
  for_each           = var.persons_can_launch ? local.people : {}
  service_account_id = google_service_account.runtime[each.key].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.person[each.key].email}"
}

# Gate 1: launch permission (create jobs) and BigQuery job running, project level.
locals {
  all_principals = merge(
    { for k, v in google_service_account.person : "person-${k}" => v.email },
    { for k, v in google_service_account.runtime : "runtime-${k}" => v.email },
  )
  launchers = { for k, v in google_service_account.person : "person-${k}" => v.email }
  runtimes  = { for k, v in google_service_account.runtime : "runtime-${k}" => v.email }
}

resource "google_project_iam_member" "launch" { # create Vertex AI jobs
  for_each = var.persons_can_launch ? merge(local.launchers, local.runtimes) : local.runtimes # runtime SA needs it for child jobs
  project  = google_project.aml.project_id
  role     = "roles/aiplatform.user"
  member   = "serviceAccount:${each.value}"
}

resource "google_project_iam_member" "bq_jobs" {
  for_each = local.all_principals
  project  = google_project.aml.project_id
  role     = "roles/bigquery.jobUser"
  member   = "serviceAccount:${each.value}"
}

# One bucket per person; only that person's runtime SA can use it.
resource "google_storage_bucket" "pl" {
  for_each                    = local.people
  project                     = google_project.aml.project_id
  name                        = "${local.aml}-pl-${each.key}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  depends_on                  = [google_project_service.aml]
}

resource "google_storage_bucket_iam_member" "runtime_rw" {
  for_each = local.people
  bucket   = google_storage_bucket.pl[each.key].name
  role     = "roles/storage.objectAdmin"
  member   = "serviceAccount:${google_service_account.runtime[each.key].email}"
}
