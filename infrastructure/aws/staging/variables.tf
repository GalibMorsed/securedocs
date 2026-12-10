variable "aws_region" {
  type    = string
  default = "us-east-1"
}
variable "project" {
  type    = string
  default = "securedocs"
}
variable "environment" {
  type    = string
  default = "staging"
  validation {
    condition     = var.environment == "staging"
    error_message = "This stack is intentionally limited to staging."
  }
}
variable "domain_name" {
  type        = string
  description = "Staging hostname covered by the ACM certificate."
}
variable "acm_certificate_arn" {
  type        = string
  description = "Prevalidated ACM certificate ARN in aws_region."
}
variable "allowed_ingress_cidrs" {
  type        = set(string)
  description = "Trusted VPN or office CIDRs permitted to reach HTTPS ingress. No public default is provided."
  validation {
    condition     = length(var.allowed_ingress_cidrs) > 0
    error_message = "At least one trusted VPN or office CIDR must be allowed."
  }
  validation {
    condition     = !contains(var.allowed_ingress_cidrs, "0.0.0.0/0")
    error_message = "Public internet ingress is not allowed for this staging stack."
  }
}
variable "image_tag" {
  type        = string
  description = "Immutable release tag already pushed to the staging ECR repositories."
}
variable "openrouter_api_key" {
  type        = string
  sensitive   = true
  description = "Rotated staging-only provider key. Supply via TF_VAR_openrouter_api_key, never commit it."
}
variable "db_instance_class" {
  type    = string
  default = "db.t4g.small"
}
variable "api_desired_count" {
  type    = number
  default = 1
}
variable "worker_desired_count" {
  type    = number
  default = 1
}
variable "alert_email" {
  type        = string
  description = "Operator email address for staging alarms; the recipient must confirm the SNS subscription."
}
