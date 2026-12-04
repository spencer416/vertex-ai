# Folder-level guardrails for the MLOps Test folder. NOT applied yet: needs
#   roles/orgpolicy.policyAdmin and roles/iam.denyAdmin on the folder (the original tester lacks them).
# Usage: terraform init && terraform plan -var folder_id=838575725788 -var 'humans=["principalSet://goog/group/ds-humans@bankingmobile.ca"]' -var 'break_glass=["principal://goog/subject/colleague@bankingmobile.ca"]'
# DRAFT: deny-policy permission names are written from the docs and NOT validated against the live API.
# If the API rejects one, remove it and record it as "not deniable" in the report.
terraform {
  required_providers { google = { source = "hashicorp/google", version = "~> 6.0" } }
}
provider "google" {}

variable "folder_id" { type = string }
variable "humans" {
  type        = list(string)
  description = "Principals for ALL real people (use ONE group principalSet). Must NOT contain service accounts."
}
variable "break_glass" {
  type    = list(string)
  default = []
}

locals {
  parent = "folders/${var.folder_id}"
}

# ---- Organisation policies (boolean constraints, enforced on the folder) ----
resource "google_org_policy_policy" "enforce" {
  for_each = toset([
    "iam.disableServiceAccountKeyCreation",
    "iam.automaticIamGrantsForDefaultServiceAccounts",
    "storage.uniformBucketLevelAccess",
    "storage.publicAccessPrevention",
  ])
  name   = "${local.parent}/policies/${each.key}"
  parent = local.parent
  spec {
    rules {
      enforce = "TRUE"
    }
  }
}

# ---- Deny policies (deny beats allow, including Owner) ----
locals {
  dp_parent = urlencode("cloudresourcemanager.googleapis.com/${local.parent}")
}

# 1. Humans cannot read bucket data (pipeline internals), even as Owner. Results go through BigQuery.
resource "google_iam_deny_policy" "no_bucket_reads" {
  parent       = local.dp_parent
  name         = "deny-humans-bucket-reads"
  display_name = "Humans cannot read GCS objects"
  rules {
    deny_rule {
      denied_principals    = var.humans
      exception_principals = var.break_glass
      denied_permissions   = ["storage.googleapis.com/objects.get", "storage.googleapis.com/objects.list"]
    }
  }
}

# 2. Humans cannot mint credentials for any service account (tokenCreator bypass).
resource "google_iam_deny_policy" "no_sa_tokens" {
  parent       = local.dp_parent
  name         = "deny-humans-sa-tokens"
  display_name = "Humans cannot mint SA tokens"
  rules {
    deny_rule {
      denied_principals    = var.humans
      exception_principals = var.break_glass
      denied_permissions = [
        "iam.googleapis.com/serviceAccounts.getAccessToken",
        "iam.googleapis.com/serviceAccounts.signBlob",
        "iam.googleapis.com/serviceAccounts.signJwt",
        "iam.googleapis.com/serviceAccounts.getOpenIdToken",
        "iam.googleapis.com/serviceAccounts.implicitDelegation",
      ]
    }
  }
}

# 3. Humans cannot launch Vertex AI jobs or act as a service account (basic Owner/Editor include actAs!).
#    Separate policy: if a name is not deny-supported, only this one fails.
resource "google_iam_deny_policy" "no_launch" {
  parent       = local.dp_parent
  name         = "deny-humans-launch"
  display_name = "Humans cannot launch or act-as"
  rules {
    deny_rule {
      denied_principals    = var.humans
      exception_principals = var.break_glass
      denied_permissions = [
        "iam.googleapis.com/serviceAccounts.actAs",
        "aiplatform.googleapis.com/pipelineJobs.create",
        "aiplatform.googleapis.com/customJobs.create",
      ]
    }
  }
}
