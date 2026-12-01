# Alerts only: an OCI budget never stops or limits a resource. Budgets live in the root
# compartment (the tenancy); this one watches the whole tenancy, so that a resource made by hand
# elsewhere is counted too.
resource "oci_budget_budget" "coedit" {
  compartment_id = var.tenancy_ocid
  display_name   = "coedit-free-tier-guard"
  description    = "Any spend at all is unexpected on an Always Free deployment"
  amount         = var.budget_amount
  reset_period   = "MONTHLY"
  target_type    = "COMPARTMENT"
  targets        = [var.tenancy_ocid]
}

resource "oci_budget_alert_rule" "actual" {
  for_each = { first = 1, half = 50, full = 100 }

  budget_id      = oci_budget_budget.coedit.id
  display_name   = "actual-${each.key}"
  type           = "ACTUAL"
  threshold      = each.value
  threshold_type = "PERCENTAGE"
  recipients     = var.alert_emails
  message        = "Coedit budget: actual spend passed ${each.value}% of the monthly amount."
}

resource "oci_budget_alert_rule" "forecast" {
  budget_id      = oci_budget_budget.coedit.id
  display_name   = "forecast-full"
  type           = "FORECAST"
  threshold      = 100
  threshold_type = "PERCENTAGE"
  recipients     = var.alert_emails
  message        = "Coedit budget: forecast spend exceeds the monthly amount."
}
