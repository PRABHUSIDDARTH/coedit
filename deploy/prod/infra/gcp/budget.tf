# Alerts only: a GCP budget does not cap spending or stop anything. A 12 GB VM is NOT covered by
# GCP's free tier, so expect real charges here: set budget_units to what you accept per month.
data "google_project" "this" {
  project_id = var.project_id
}

resource "google_billing_budget" "coedit" {
  billing_account = var.billing_account_id
  display_name    = "coedit-monthly"

  budget_filter {
    projects = ["projects/${data.google_project.this.number}"]
    # count spend before trial or promotional credits, so that credits do not hide it
    credit_types_treatment = "EXCLUDE_ALL_CREDITS"
  }

  amount {
    specified_amount {
      currency_code = var.budget_currency
      units         = tostring(var.budget_units)
    }
  }

  dynamic "threshold_rules" {
    for_each = [0.5, 0.9, 1.0]
    content {
      threshold_percent = threshold_rules.value
      spend_basis       = "CURRENT_SPEND"
    }
  }

  threshold_rules {
    threshold_percent = 1.0
    spend_basis       = "FORECASTED_SPEND"
  }

  # with no channel listed, mail goes to the billing account's administrators and users
  all_updates_rule {
    monitoring_notification_channels = var.notification_channel_ids
    disable_default_iam_recipients   = false
  }
}
