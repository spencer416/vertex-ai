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
variable "parent_folder" { default = "folders/92196398346" } # User Sandboxes / sogawa
variable "suffix" { default = "mlt" }                         # project IDs are global; change if taken
variable "billing_account" {
  default = null # set to 00D44D-AF83FB-64DD98 once billing link is permitted
}
variable "admin" { default = "user:sogawa@bankingmobile.ca" }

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
