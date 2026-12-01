# Google provider 7.x: on 6.x Cloud Run's IAP switch does not exist and every
# apply silently turns IAP off (Landing, Oct 2026). Commit .terraform.lock.hcl.
terraform {
  required_version = ">= 1.17"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 7.0"
    }
    # Only for the IAP service agent (google_project_service_identity).
    google-beta = {
      source  = "hashicorp/google-beta"
      version = "~> 7.0"
    }
  }
  # State lives in its own bucket, named in tfvars/<env>.backend.
  backend "gcs" {}
}
