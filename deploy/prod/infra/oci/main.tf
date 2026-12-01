# OCI network rules. Not applied by anything in this repository. See ../README.md.
terraform {
  required_version = ">= 1.6"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = ">= 6.0"
    }
  }
}

provider "oci" {
  region = var.region
}

resource "oci_core_vcn" "coedit" {
  compartment_id = var.compartment_ocid
  display_name   = "coedit"
  cidr_blocks    = [var.vcn_cidr]
}

resource "oci_core_internet_gateway" "coedit" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.coedit.id
  display_name   = "coedit"
}

resource "oci_core_route_table" "public" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.coedit.id
  display_name   = "coedit-public"

  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.coedit.id
  }
}

# A new VCN's default security list admits SSH from anywhere. Taking it over with no rules
# removes that, and keeps a resource later put on the default list closed.
resource "oci_core_default_security_list" "closed" {
  manage_default_resource_id = oci_core_vcn.coedit.default_security_list_id
  display_name               = "coedit-default-closed"
}

# The only list on the subnet. What it does not allow is denied.
# Do not add a network security group to the VM: its rules would ADD to these.
resource "oci_core_security_list" "public" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.coedit.id
  display_name   = "coedit-public"

  dynamic "ingress_security_rules" {
    for_each = [80, 443]
    content {
      protocol  = "6" # TCP
      source    = "0.0.0.0/0"
      stateless = false
      tcp_options {
        min = ingress_security_rules.value
        max = ingress_security_rules.value
      }
    }
  }

  ingress_security_rules {
    protocol  = "6"
    source    = var.ssh_source_cidr
    stateless = false
    tcp_options {
      min = 22
      max = 22
    }
  }

  egress_security_rules {
    protocol    = "all"
    destination = "0.0.0.0/0"
    stateless   = false
  }
}

resource "oci_core_subnet" "public" {
  compartment_id    = var.compartment_ocid
  vcn_id            = oci_core_vcn.coedit.id
  display_name      = "coedit-public"
  cidr_block        = var.subnet_cidr
  route_table_id    = oci_core_route_table.public.id
  security_list_ids = [oci_core_security_list.public.id]
}
