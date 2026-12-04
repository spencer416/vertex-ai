terraform {
  required_version = ">= 1.5"
  required_providers {
    google = { source = "hashicorp/google", version = "~> 6.0" }
  }
}

provider "google" {
  region = var.region
}

variable "region" { default = "us-central1" }
variable "parent_folder" {} # e.g. folders/123456789012 (a folder you may create folders/projects in)
variable "suffix" { default = "mlt" }                         # project IDs are global; change if taken
variable "billing_account" {
  default = null # set to <BILLING_ACCOUNT_ID> once billing link is permitted
}
variable "admin" {} # e.g. user:you@example.com (Owner; used for tag-loader grant)

locals {
  edw = "tng-edw-tqa-${var.suffix}"
  aml = "tng-aml-tqa-${var.suffix}"
}

resource "google_folder" "mlops" {
  display_name        = "MLOps Test"
  parent              = var.parent_folder
  deletion_protection = false
}

resource "google_project" "edw" {
  project_id          = local.edw
  name                = local.edw
  folder_id           = google_folder.mlops.name
  billing_account     = var.billing_account
  auto_create_network = false
  deletion_policy     = "DELETE"
}

resource "google_project" "aml" {
  project_id          = local.aml
  name                = local.aml
  folder_id           = google_folder.mlops.name
  billing_account     = var.billing_account
  auto_create_network = false
  deletion_policy     = "DELETE"
}

locals {
  edw_apis = ["bigquery", "bigquerydatapolicy", "datacatalog", "cloudresourcemanager", "iam"]
  aml_apis = ["aiplatform", "bigquery", "storage", "iam", "iamcredentials", "cloudresourcemanager", "logging", "artifactregistry", "compute"]
}

resource "google_project_service" "edw" {
  for_each           = toset(local.edw_apis)
  project            = google_project.edw.project_id
  service            = "${each.key}.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service" "aml" {
  for_each           = toset(local.aml_apis)
  project            = google_project.aml.project_id
  service            = "${each.key}.googleapis.com"
  disable_on_destroy = false
}
