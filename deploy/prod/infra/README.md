# Firewall and budget alerts, as code

**Written, never applied, and never validated:** no Terraform or OpenTofu was installed where this
was written, so not even `terraform validate` has run. Read the plan output before any apply.

| Directory | What it declares |
|---|---|
| `oci/` | A VCN, one public subnet, its security list, an emptied default security list, a budget with alerts |
| `gcp/` | A custom VPC, one subnet, three firewall rules, a budget with alerts |

Use **one** of the two. Neither creates the VM: [DEPLOY.md](../../../docs/DEPLOY.md) does, and says
which network to put it in. The rules are the same in both:

| Inbound | From |
|---|---|
| TCP 80, TCP 443 | anywhere |
| TCP 22 | `ssh_source_cidr` only |
| everything else (UDP and ICMP included) | denied |

Outbound is open: the VM needs it for certificates, image builds, model providers and NexusCloud.
`ssh_source_cidr` defaults to `203.0.113.10/32`, an address reserved for documentation, so **SSH
stays closed until you set your own address**. With no ICMP at all, path-MTU discovery messages are
dropped too; if large transfers stall, that is the first thing to check.

A budget **alerts; it does not cap or stop spending**.

```bash
cd deploy/prod/infra/oci          # or gcp
cp terraform.tfvars.example terraform.tfvars   # gitignored
terraform init && terraform validate && terraform plan
```

State files and `terraform.tfvars` are gitignored: state can hold sensitive values.
