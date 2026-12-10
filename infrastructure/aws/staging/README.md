# AWS staging

This Terraform stack creates a restricted HTTPS ingress, private ECS/Fargate services for the API, worker, and production frontend, private RDS PostgreSQL with pgvector, authenticated TLS Redis, a non-public versioned S3 document bucket, CloudWatch logs/alarms, and Secrets Manager runtime secrets. PostgreSQL and Redis have no public route. The ECS worker runs as UID/GID `10001`; the Nginx frontend runs unprivileged.

## Prerequisites

- AWS credentials with permission to create the listed networking, ECS, RDS, ElastiCache, S3, ECR, IAM, ACM listener, Secrets Manager, CloudWatch, and SNS resources.
- A prevalidated ACM certificate in the selected region and a DNS zone you can update.
- A remote Terraform state bucket and DynamoDB lock table. Enable encryption and versioning on the state bucket and restrict access because Terraform state contains generated database/Redis URLs and secret values.
- A VPN or office CIDR for `allowed_ingress_cidrs`. The HTTPS load balancer has no public CIDR default.
- A newly rotated staging OpenRouter key. Do not reuse the key previously exposed in chat.

Copy `backend.hcl.example` to an untracked `backend.hcl`, and `terraform.tfvars.example` to an untracked `terraform.tfvars`. Replace the sample hostname, certificate, trusted ingress CIDR, image tag, and alert address. Provide the staging provider key through `TF_VAR_openrouter_api_key` in the shell or CI secret store; never put it in a committed tfvars file.

## Bootstrap and deploy

From this directory:

```powershell
terraform init -backend-config=backend.hcl
terraform fmt -check -recursive
terraform validate
```

Create just the immutable image repositories first:

```powershell
terraform apply -target=aws_ecr_repository.api -target=aws_ecr_repository.frontend -var-file=terraform.tfvars
```

Build and push images with the same immutable tag used by `image_tag`:

```powershell
$account = aws sts get-caller-identity --query Account --output text
$region = "us-east-1"
$tag = "staging-2026-12-10"
$backendRepo = terraform output -raw backend_ecr_repository
$frontendRepo = terraform output -raw frontend_ecr_repository
aws ecr get-login-password --region $region | docker login --username AWS --password-stdin "$account.dkr.ecr.$region.amazonaws.com"
docker build -t "$backendRepo`:$tag" ../../../backend
docker build -t "$frontendRepo`:$tag" ../../../frontend
docker push "$backendRepo`:$tag"
docker push "$frontendRepo`:$tag"
```

Then apply the full stack. Terraform provisions resources; migrations remain a deliberate release step:

```powershell
terraform apply -var-file=terraform.tfvars
aws ecs run-task --cluster securedocs-staging --launch-type FARGATE --task-definition securedocs-staging-api --network-configuration "awsvpcConfiguration={subnets=[SUBNET_ID],securityGroups=[SECURITY_GROUP_ID],assignPublicIp=DISABLED}" --overrides '{"containerOverrides":[{"name":"api","command":["alembic","upgrade","head"]}]}'
```

Use the private subnet and API security group from the Terraform state for the one-off migration task. Verify its exit code before shifting users to the deployment. Create a DNS record for the configured staging hostname pointing to the ALB DNS output. Confirm the SNS email subscription, HTTPS health checks, and the end-to-end synthetic document journey before inviting pilot users.

The single NAT gateway and single-node staging Redis keep the starter footprint smaller but are availability limits; review costs and resilience before production. `terraform destroy` is intentionally blocked by RDS deletion protection and the non-destroyable document bucket until you explicitly change those safeguards.
