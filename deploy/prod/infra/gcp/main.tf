# GCP network rules. Not applied by anything in this repository. See ../README.md.
terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
  # the budget API needs a quota project when called with a person's own credentials
  billing_project       = var.project_id
  user_project_override = true
}

# Not the "default" network: that one ships rules opening SSH, RDP and ICMP to everyone.
resource "google_compute_network" "coedit" {
  name                    = "coedit"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "public" {
  name          = "coedit-public"
  network       = google_compute_network.coedit.id
  region        = var.region
  ip_cidr_range = var.subnet_cidr
}

resource "google_compute_firewall" "web" {
  name          = "coedit-allow-web"
  network       = google_compute_network.coedit.id
  direction     = "INGRESS"
  priority      = 1000
  source_ranges = ["0.0.0.0/0"]
  target_tags   = [var.vm_tag]

  allow {
    protocol = "tcp"
    ports    = ["80", "443"]
  }
}

resource "google_compute_firewall" "ssh" {
  name          = "coedit-allow-ssh"
  network       = google_compute_network.coedit.id
  direction     = "INGRESS"
  priority      = 1000
  source_ranges = [var.ssh_source_cidr]
  target_tags   = [var.vm_tag]

  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

# GCP already denies unmatched ingress. Written out so that it is visible, and so that a
# lower-priority allow rule added later does not open anything.
resource "google_compute_firewall" "deny_rest" {
  name          = "coedit-deny-ingress"
  network       = google_compute_network.coedit.id
  direction     = "INGRESS"
  priority      = 65000
  source_ranges = ["0.0.0.0/0"]

  deny {
    protocol = "all"
  }
}
