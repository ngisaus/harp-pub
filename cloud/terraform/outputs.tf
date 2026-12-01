output "bucket" {
  value = google_storage_bucket.harp.name
}

output "runner" {
  value = google_service_account.runner.email
}

output "image" {
  value = var.image_tag == "" ? "(no job yet)" : local.image
}

output "console_url" {
  value = local.web ? google_cloud_run_v2_service.console[0].uri : "(not deployed)"
}

output "portal_url" {
  # Cloud Run's deterministic address: the one added to the identity
  # project's authorised domains, and the one Harmac is given.
  value = local.web ? local.portal_url : "(not deployed)"
}
