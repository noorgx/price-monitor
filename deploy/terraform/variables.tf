variable "region" {
  type    = string
  default = "us-east-1"
}
variable "env" {
  type    = string
  default = "prod"
}
variable "image_py" {
  description = "ECR image of the Python services (Dockerfile)"
  type        = string
}
variable "image_rust" {
  description = "ECR image of the Rust services (Dockerfile.rust)"
  type        = string
}
variable "certificate_arn" {
  type = string
}
variable "alarm_email" {
  type = string
}
variable "fetcher_min" {
  type    = number
  default = 2
}
variable "fetcher_max" {
  type    = number
  default = 10
}
