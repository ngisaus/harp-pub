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
