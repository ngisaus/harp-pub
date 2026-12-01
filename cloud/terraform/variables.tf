variable "project" {
  description = "The TraceMark project HARP is deployed into."
  type        = string
}

variable "region" {
  type    = string
  default = "us-west1"
}

variable "image_tag" {
  description = "HARP version to run, e.g. 0.67.1. Empty: no job yet (the first apply, before an image is built)."
  type        = string
  default     = ""
}

variable "tracemark_dataset" {
  description = "TraceMark's integration dataset in the same project, which HARP loads."
  type        = string
  default     = "tracemark_integration"
}

variable "config" {
  description = "The HARP config the console, portal and job use; its cloud: section holds the access lists."
  type        = string
  default     = "harmac-dev"
}

variable "web" {
  description = "Deploy the console and portal (needs image_tag)."
  type        = bool
  default     = true
}

variable "firebase_api_key" {
  description = "Override for the portal's browser key. Empty: HARP's own key (google_apikeys_key.portal)."
  type        = string
  default     = ""
}
