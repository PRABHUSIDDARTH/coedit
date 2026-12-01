variable "region" {
  description = "Your home region: Always Free compute must be created there"
  type        = string
}

variable "tenancy_ocid" {
  type = string
}

variable "compartment_ocid" {
  description = "Compartment for the network"
  type        = string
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

variable "vcn_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "subnet_cidr" {
  type    = string
  default = "10.20.1.0/24"
}

variable "budget_amount" {
  description = "Monthly amount in the tenancy's currency; 1 is the smallest useful value"
  type        = number
  default     = 1
}

variable "alert_emails" {
  description = "Comma-separated addresses for budget alerts"
  type        = string
}
