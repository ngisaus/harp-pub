output "bucket" {
  value = google_storage_bucket.harp.name
}

output "runner" {
  value = google_service_account.runner.email
}

output "image" {
  value = var.image_tag == "" ? "(no job yet)" : local.image
}
