# HARP in a TraceMark project: the job, its bucket, image store, identity,
# Fellwatch key and access. The admin console and user portal are in web.tf. Everything is named harp; nothing of TraceMark's is created or
# changed, except one grant on its integration dataset so HARP can load it.
#
# The Fellwatch key's value never passes through Terraform: the secret is
# created empty and the key is added with `setup.ps1 -Step key`.

# Calls are billed to and checked against this project, not whatever quota
# project the local sign-in (ADC) happens to have: the API Keys API refuses
# without one.
provider "google" {
  project               = var.project
  region                = var.region
  user_project_override = true
  billing_project       = var.project
}

provider "google-beta" {
  project               = var.project
  region                = var.region
  user_project_override = true
  billing_project       = var.project
}

locals {
  bucket = "${var.project}-harp"
  image  = "${var.region}-docker.pkg.dev/${var.project}/harp/harp:${var.image_tag}"
}

# APIs. Never switched off by a destroy: TraceMark uses some of them too.
resource "google_project_service" "api" {
  for_each = toset([
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "iam.googleapis.com",
  ])
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "harp" {
  repository_id = "harp"
  location      = var.region
  format        = "DOCKER"
  depends_on    = [google_project_service.api]
}

# HARP's state: library, quarantine, data (intake, runs, ledgers). Versioned,
# so an overwritten or deleted file - the ledger above all - can be recovered.
resource "google_storage_bucket" "harp" {
  name                        = local.bucket
  location                    = upper(var.region)
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  versioning {
    enabled = true
  }
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_service_account" "runner" {
  account_id   = "harp-runner"
  display_name = "HARP job"
}

resource "google_storage_bucket_iam_member" "runner_state" {
  bucket = google_storage_bucket.harp.name
  role   = "roles/storage.objectAdmin"
  member = google_service_account.runner.member
}

resource "google_secret_manager_secret" "fellwatch_key" {
  secret_id = "fellwatch-key"
  replication {
    auto {}
  }
  depends_on = [google_project_service.api]
}

resource "google_secret_manager_secret_iam_member" "runner_key" {
  secret_id = google_secret_manager_secret.fellwatch_key.id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.runner.member
}

# Loading TraceMark: write the integration tables, read the replies. One
# member added to the dataset; its other access is left as it is.
resource "google_bigquery_dataset_iam_member" "runner_load" {
  dataset_id = var.tracemark_dataset
  role       = "roles/bigquery.dataEditor"
  member     = google_service_account.runner.member
}

resource "google_project_iam_member" "runner_jobs" {
  project = var.project
  role    = "roles/bigquery.jobUser"
  member  = google_service_account.runner.member
}

# The job. Created once an image exists (image_tag set). One command per
# execution; harp.cloudrun locks the bucket, so executions never overlap.
resource "google_cloud_run_v2_job" "harp" {
  count               = var.image_tag == "" ? 0 : 1
  name                = "harp"
  location            = var.region
  deletion_protection = true

  template {
    task_count = 1
    template {
      service_account = google_service_account.runner.email
      timeout         = "21600s"
      max_retries     = 0
      containers {
        image = local.image
        resources {
          limits = {
            cpu    = "2"
            memory = "4Gi"
          }
        }
        env {
          name  = "HARP_BUCKET"
          value = google_storage_bucket.harp.name
        }
        env {
          name = "FELLWATCH_KEY"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.fellwatch_key.secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [client, client_version]
  }

  depends_on = [
    google_secret_manager_secret_iam_member.runner_key,
    google_storage_bucket_iam_member.runner_state,
  ]
}
