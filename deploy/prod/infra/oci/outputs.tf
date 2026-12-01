output "subnet_id" {
  description = "Put the VM in this subnet, with no network security group"
  value       = oci_core_subnet.public.id
}
