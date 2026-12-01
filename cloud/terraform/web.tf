# The admin console and the client portal: two Cloud Run services from the
# job's image, each with its own service account and only what it needs.
#
# Console: behind IAP (Google provider 7.x owns the switch - on 6.x every
# apply silently turned it off). Who gets in comes from the config's
# cloud.console lists, so removing someone there removes their access on the
# next apply. The app checks the signed IAP header and its own lists again.
#
# Portal: open to the internet, as TraceMark's own app is; the app signs
# people in with TraceMark's Firebase and refuses anyone not on its list.
# invoker_iam_disabled rather than an allUsers grant, so no public IAM
# binding is made.
#
# Nothing of TraceMark's is changed here. The portal's address still has to
# be added to the identity project's authorised domains: setup.ps1 -Step
# portaldomain adds that one entry and leaves the rest as they are.

data "google_project" "this" {
  project_id = var.project
}

locals {
  web      = var.image_tag != "" && var.web
  cloudcfg = yamldecode(file("${path.module}/../../harp/configs/${var.config}.yaml"))["cloud"]
  admins   = toset(try(local.cloudcfg.console.admins, []))
  viewers  = toset(try(coalescelist(local.cloudcfg.console.viewers, []), []))
  viewer_domains = toset(try(local.cloudcfg.console.viewer_domains, []))
  # IAP can grant a whole domain only if it is a Google Workspace or Cloud
  # Identity domain; ngis.com.au is not, and IAM silently drops the grant.
  # So IAP gets its own list; the app still checks viewer_domains.
  iap_domains = toset(try(local.cloudcfg.console.iap_domains, local.cloudcfg.console.viewer_domains, []))
  iap_agent = "serviceAccount:service-${data.google_project.this.number}@gcp-sa-iap.iam.gserviceaccount.com"
  job_name  = "projects/${var.project}/locations/${var.region}/jobs/harp"
  objects   = "projects/_/buckets/${local.bucket}/objects/"
  # Cloud Run's deterministic address for a service.
  portal_url = "https://harp-portal-${data.google_project.this.number}.${var.region}.run.app"
  starters = {
    console = google_service_account.console.member
    portal  = google_service_account.portal.member
  }
}

resource "google_project_service" "web_api" {
  for_each           = toset(["iap.googleapis.com", "apikeys.googleapis.com"])
  service            = each.value
  disable_on_destroy = false
}

# The IAP service agent: created once, so it can be given run.invoker.
resource "google_project_service_identity" "iap" {
  provider   = google-beta
  project    = var.project
  service    = "iap.googleapis.com"
  depends_on = [google_project_service.web_api]
}

resource "google_service_account" "console" {
  account_id   = "harp-console"
  display_name = "HARP admin console"
}

resource "google_service_account" "portal" {
  account_id   = "harp-portal"
  display_name = "HARP client portal"
}

# ── the bucket ────────────────────────────────────────────────────────────

# The console sees and changes everything (the app lets only admins change).
resource "google_storage_bucket_iam_member" "console_all" {
  bucket = google_storage_bucket.harp.name
  role   = "roles/storage.objectAdmin"
  member = google_service_account.console.member
}

# The portal reads everything it shows...
resource "google_storage_bucket_iam_member" "portal_read" {
  bucket = google_storage_bucket.harp.name
  role   = "roles/storage.objectViewer"
  member = google_service_account.portal.member
}

# ...and writes only its own folders, the activity log, and the intake (a
# commit copies the draft into the month's next submission folder).
resource "google_storage_bucket_iam_member" "portal_write" {
  bucket = google_storage_bucket.harp.name
  role   = "roles/storage.objectAdmin"
  member = google_service_account.portal.member
  condition {
    title       = "portal-folders"
    description = "portal/, activity/ and the intake only"
    expression  = join(" || ", [
      "resource.name.startsWith(\"${local.objects}portal/\")",
      "resource.name.startsWith(\"${local.objects}activity/\")",
      "resource.name.startsWith(\"${local.objects}state/data/intake/\")",
    ])
  }
}

# ── starting the job ──────────────────────────────────────────────────────

# run.developer on the job only: run it with arguments (runWithOverrides) and
# read its executions. Nothing else in the project.
resource "google_cloud_run_v2_job_iam_member" "start" {
  for_each = { for k, v in local.starters : k => v if var.image_tag != "" }
  name     = google_cloud_run_v2_job.harp[0].name
  location = var.region
  role     = "roles/run.developer"
  member   = each.value
}

# An execution runs as harp-runner; starting one may need to act as it.
resource "google_service_account_iam_member" "act_as_runner" {
  for_each           = local.starters
  service_account_id = google_service_account.runner.name
  role               = "roles/iam.serviceAccountUser"
  member             = each.value
}

# ── the services ──────────────────────────────────────────────────────────

resource "google_cloud_run_v2_service" "console" {
  count               = local.web ? 1 : 0
  name                = "harp-console"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false
  iap_enabled         = true

  template {
    service_account                  = google_service_account.console.email
    timeout                          = "900s"
    max_instance_request_concurrency = 20
    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }
    containers {
      image   = local.image
      command = ["python", "-m", "harp.web", "console"]
      resources {
        limits = {
          cpu    = "1"
          memory = "2Gi"
        }
        cpu_idle = true
      }
      env {
        name  = "HARP_CONFIG"
        value = var.config
      }
      env {
        name  = "HARP_STORE"
        value = "gs://${google_storage_bucket.harp.name}"
      }
      env {
        name  = "HARP_JOB"
        value = local.job_name
      }
      env {
        name  = "HARP_IAP_AUDIENCE"
        value = "/projects/${data.google_project.this.number}/locations/${var.region}/services/harp-console"
      }
      startup_probe {
        http_get {
          path = "/health"
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [client, client_version]
  }
  depends_on = [google_project_service.web_api]
}

resource "google_cloud_run_v2_service" "portal" {
  count                = local.web ? 1 : 0
  name                 = "harp-portal"
  location             = var.region
  ingress              = "INGRESS_TRAFFIC_ALL"
  deletion_protection  = false
  invoker_iam_disabled = true

  template {
    service_account                  = google_service_account.portal.email
    timeout                          = "900s"
    max_instance_request_concurrency = 20
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }
    containers {
      image   = local.image
      command = ["python", "-m", "harp.web", "portal"]
      resources {
        limits = {
          cpu    = "1"
          memory = "2Gi"
        }
        cpu_idle = true
      }
      env {
        name  = "HARP_CONFIG"
        value = var.config
      }
      env {
        name  = "HARP_STORE"
        value = "gs://${google_storage_bucket.harp.name}"
      }
      env {
        name  = "HARP_JOB"
        value = local.job_name
      }
      env {
        # A browser key: sent to every visitor's browser by design, so not a
        # secret. HARP's own key, below.
        name  = "FIREBASE_API_KEY"
        value = var.firebase_api_key != "" ? var.firebase_api_key : google_apikeys_key.portal.key_string
      }
      startup_probe {
        http_get {
          path = "/health"
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [client, client_version]
  }
}

# The portal's own browser key for TraceMark's sign-in. Any key in the
# identity project works with its Firebase; a key of HARP's own means
# TraceMark's key and its restrictions are left exactly as they are. Limited
# to the two sign-in APIs, and to pages on the portal and the project's
# Firebase sign-in handler.
resource "google_apikeys_key" "portal" {
  name         = "harp-portal-signin"
  display_name = "HARP portal sign-in"
  restrictions {
    api_targets {
      service = "identitytoolkit.googleapis.com"
    }
    api_targets {
      service = "securetoken.googleapis.com"
    }
    browser_key_restrictions {
      allowed_referrers = [
        "${local.portal_url}/*",
        "https://${var.project}.firebaseapp.com/*",
        "http://localhost:8082/*",
      ]
    }
  }
  depends_on = [google_project_service.web_api]
}

# ── who reaches the console ───────────────────────────────────────────────

resource "google_cloud_run_v2_service_iam_member" "iap_invoker" {
  count      = local.web ? 1 : 0
  name       = google_cloud_run_v2_service.console[0].name
  location   = var.region
  role       = "roles/run.invoker"
  member     = local.iap_agent
  depends_on = [google_project_service_identity.iap]
}

resource "google_iap_web_cloud_run_service_iam_member" "admin" {
  for_each               = local.web ? setunion(local.admins, local.viewers) : toset([])
  project                = var.project
  location               = var.region
  cloud_run_service_name = google_cloud_run_v2_service.console[0].name
  role                   = "roles/iap.httpsResourceAccessor"
  member                 = "user:${each.value}"
}

resource "google_iap_web_cloud_run_service_iam_member" "viewers" {
  for_each               = local.web ? local.iap_domains : toset([])
  project                = var.project
  location               = var.region
  cloud_run_service_name = google_cloud_run_v2_service.console[0].name
  role                   = "roles/iap.httpsResourceAccessor"
  member                 = "domain:${each.value}"
}
