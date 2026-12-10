output "staging_url" {
  value = "https://${var.domain_name}"
}

output "load_balancer_dns_name" {
  value = aws_lb.staging.dns_name
}

output "private_document_bucket" {
  value = aws_s3_bucket.documents.bucket
}

output "database_endpoint" {
  value = aws_db_instance.postgres.address
}

output "redis_endpoint" {
  value = aws_elasticache_replication_group.redis.primary_endpoint_address
}

output "backend_ecr_repository" {
  value = aws_ecr_repository.api.repository_url
}

output "frontend_ecr_repository" {
  value = aws_ecr_repository.frontend.repository_url
}
