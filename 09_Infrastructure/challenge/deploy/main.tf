# Session 17's main.tf, adapted from Azure + AKS to what this app actually runs on: one GCP VM.
# The VM already exists, so this file DESCRIBES it: `terraform import` it before any apply, and read
# the plan for destroys first. Run Terraform from WSL, never from Windows.
#
# No real project, network or host name is committed: all of them are variables.

# No defaults: every value has to match the VM that already exists, or the plan replaces it.
variable "project"      {}
variable "region"       {}   # where data may live is a checklist question for the DPO
variable "zone"         {}
variable "network"      {}   # the customer's VPC
variable "subnetwork"   {}
variable "vm_name"      {}
variable "machine_type" {}   # the app needs about 1 GB and 2 CPU (measured); the rest of the stack shares the VM
variable "boot_image"   {}   # the customer's approved base image, if there is one: a checklist question

provider "google" {
  project = var.project
  region  = var.region
}

# The VM's own identity. It calls no Google API today except logging, so it gets only that.
resource "google_service_account" "vm" {
  account_id   = "${var.vm_name}-vm"
  display_name = "Research digest VM"
}

resource "google_project_iam_member" "vm_logs" {
  project = var.project
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${google_service_account.vm.email}"
}

resource "google_compute_instance" "vm" {
  name         = var.vm_name
  zone         = var.zone
  machine_type = var.machine_type
  tags         = [var.vm_name]   # the IAP firewall rule below targets this tag

  boot_disk {
    initialize_params {
      image = var.boot_image
    }
  }

  network_interface {
    network    = var.network
    subnetwork = var.subnetwork
    # No access_config block: no public IP. Users reach the app only through the SSO proxy,
    # admins and CI through IAP TCP forwarding.
  }

  service_account {
    email  = google_service_account.vm.email
    scopes = ["cloud-platform"]   # what it may do is decided by IAM roles, not scopes
  }

  shielded_instance_config {
    enable_secure_boot = true
  }

  metadata = {
    enable-oslogin = "TRUE"   # SSH access follows Google IAM, no keys left on the VM
  }
}

# SSH only from Google's IAP range: the deploy job and admins tunnel through IAP.
resource "google_compute_firewall" "iap_ssh" {
  name          = "${var.vm_name}-iap-ssh"
  network       = var.network
  direction     = "INGRESS"
  source_ranges = ["35.235.240.0/20"]
  target_tags   = [var.vm_name]
  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}
