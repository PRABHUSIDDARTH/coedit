variable "project_id" {
  type = string
}

variable "billing_account_id" {
  type = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "subnet_cidr" {
  type    = string
  default = "10.30.1.0/24"
}

variable "vm_tag" {
  description = "Network tag the VM must carry for the allow rules to apply"
  type        = string
  default     = "coedit-vm"
}

variable "ssh_source_cidr" {
  description = "The only address range SSH is accepted from. The default is a documentation address: SSH stays closed."
  type        = string
  default     = "203.0.113.10/32"

  validation {
    condition     = can(cidrhost(var.ssh_source_cidr, 0)) && try(tonumber(split("/", var.ssh_source_cidr)[1]) >= 24, false)
    error_message = "ssh_source_cidr must be an IPv4 range of /24 or narrower, never 0.0.0.0/0."
  }
}

variable "budget_units" {
  description = "Monthly budget in whole currency units. No default: the VM is a paid one."
  type        = number
}

variable "budget_currency" {
  description = "Must be the billing account's currency"
  type        = string
  default     = "USD"
}

variable "notification_channel_ids" {
  description = "Extra Cloud Monitoring notification channels, at most 5"
  type        = list(string)
  default     = []
}
