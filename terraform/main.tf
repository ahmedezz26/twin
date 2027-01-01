# Data source to get current AWS account ID
data "aws_caller_identity" "current" {}

# Data source to get current AWS region
data "aws_region" "current" {}

locals {
  aliases = var.use_custom_domain && var.root_domain != "" ? [
    var.root_domain,
    "www.${var.root_domain}"
  ] : []

  name_prefix = "${var.project_name}-${var.environment}"

  # SSM parameter holding the OpenRouter API key - created by hand, not by Terraform,
  # so the key never ends up in the Terraform state
  openrouter_key_param = "/${var.project_name}/${var.environment}/openrouter_api_key"

  # SSM parameter holding the address of the PostgreSQL database, with its password - also created by hand.
  # It must exist before a deploy: without it the chat can't save or load conversations
  database_url_param = "/${var.project_name}/${var.environment}/database_url"

  # SSM parameter holding the secret key of the Langfuse project - also created by hand.
  # Without it the twin answers as always, but records nothing
  langfuse_secret_key_param = "/${var.project_name}/${var.environment}/langfuse_secret_key"

  # Telegram bot settings (bot token, webhook secret, chat id) - also created by hand in SSM,
  # shared by all environments because there is one bot
  telegram_param_prefix = "/${var.project_name}/telegram"

  # Q&A the twin learns from Telegram replies - this bucket is created by hand, NOT by Terraform,
  # so destroying an environment never wipes what the twin has learned
  knowledge_bucket = "${var.project_name}-knowledge-${data.aws_caller_identity.current.account_id}"

  # What the backend reads as its settings (backend/config.py)
  backend_environment = merge(local.langfuse_environment, {
    CORS_ORIGINS                = var.use_custom_domain ? "https://${var.root_domain},https://www.${var.root_domain}" : "https://${aws_cloudfront_distribution.main.domain_name}"
    S3_BUCKET                   = aws_s3_bucket.memory.id
    USE_S3                      = "true"
    OPENROUTER_MODEL            = var.openrouter_model
    OPENROUTER_REASONING_EFFORT = var.openrouter_reasoning_effort
    OPENROUTER_API_KEY_PARAM    = local.openrouter_key_param
    KNOWLEDGE_BUCKET            = local.knowledge_bucket
    # Parameter names only - the Lambda reads the values from SSM at runtime
    DATABASE_URL_PARAM            = local.database_url_param
    TELEGRAM_BOT_TOKEN_PARAM      = "${local.telegram_param_prefix}/bot_token"
    TELEGRAM_WEBHOOK_SECRET_PARAM = "${local.telegram_param_prefix}/webhook_secret"
    TELEGRAM_CHAT_ID_PARAM        = "${local.telegram_param_prefix}/chat_id"
    # Sign in with Google (backend/auth.py). Nothing here is secret: the client ID is also in the page.
    # The same values as in compose.yaml, a test compares them
    AUTH_ISSUER   = "https://accounts.google.com"
    AUTH_AUDIENCE = "91984747500-cs3cebmt04rr0553ksabc3u3mciutqi2.apps.googleusercontent.com"
    AUTH_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
  })

  # Traces of the chats whose visitors agreed to it (backend/tracing.py), on Langfuse's servers in the EU:
  # the page promises that. Without the public key, e.g. in a deploy from a laptop, nothing is recorded
  langfuse_environment = var.langfuse_public_key == "" ? {} : {
    LANGFUSE_PUBLIC_KEY       = var.langfuse_public_key
    LANGFUSE_SECRET_KEY_PARAM = local.langfuse_secret_key_param
    LANGFUSE_BASE_URL         = "https://cloud.langfuse.com"
    LANGFUSE_ENVIRONMENT      = "live"
    LANGFUSE_RELEASE          = var.release
  }

  common_tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

# S3 bucket for the notification counters (the conversations are in PostgreSQL)
resource "aws_s3_bucket" "memory" {
  bucket = "${local.name_prefix}-memory-${data.aws_caller_identity.current.account_id}"
  tags   = local.common_tags
}

resource "aws_s3_bucket_public_access_block" "memory" {
  bucket = aws_s3_bucket.memory.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "memory" {
  bucket = aws_s3_bucket.memory.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# S3 bucket for frontend static website
resource "aws_s3_bucket" "frontend" {
  bucket = "${local.name_prefix}-frontend-${data.aws_caller_identity.current.account_id}"
  tags   = local.common_tags
}

resource "aws_s3_bucket_public_access_block" "frontend" {
  bucket = aws_s3_bucket.frontend.id

  block_public_acls       = false
  block_public_policy     = false
  ignore_public_acls      = false
  restrict_public_buckets = false
}

resource "aws_s3_bucket_website_configuration" "frontend" {
  bucket = aws_s3_bucket.frontend.id

  index_document {
    suffix = "index.html"
  }

  error_document {
    key = "404.html"
  }
}

resource "aws_s3_bucket_policy" "frontend" {
  bucket = aws_s3_bucket.frontend.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "PublicReadGetObject"
        Effect    = "Allow"
        Principal = "*"
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.frontend.arn}/*"
      },
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.frontend]
}

# IAM role for Lambda
resource "aws_iam_role" "lambda_role" {
  name = "${local.name_prefix}-lambda-role"
  tags = local.common_tags

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_basic" {
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
  role       = aws_iam_role.lambda_role.name
}

# Allow the Lambda to read only the OpenRouter API key, the database address, Langfuse's key and the Telegram parameters
resource "aws_iam_role_policy" "lambda_ssm_openrouter_key" {
  name = "${local.name_prefix}-read-openrouter-key"
  role = aws_iam_role.lambda_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = "ssm:GetParameter"
        Resource = [
          "arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter${local.openrouter_key_param}",
          "arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter${local.database_url_param}",
          "arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter${local.langfuse_secret_key_param}",
          "arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter${local.telegram_param_prefix}/*",
        ]
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "lambda_s3" {
  policy_arn = "arn:aws:iam::aws:policy/AmazonS3FullAccess"
  role       = aws_iam_role.lambda_role.name
}

# No other website may show our page inside its own, to trick visitors into clicking things on it (clickjacking).
# The rest of the Content Security Policy is in the pages themselves (frontend/scripts/add-csp.mjs): browsers apply both.
resource "aws_cloudfront_response_headers_policy" "frontend" {
  name = "${local.name_prefix}-frontend-headers"

  security_headers_config {
    content_security_policy {
      content_security_policy = "frame-ancestors 'none'"
      override                = true
    }
  }
}

# CloudFront distribution
resource "aws_cloudfront_distribution" "main" {
  aliases = local.aliases

  viewer_certificate {
    acm_certificate_arn            = var.use_custom_domain ? aws_acm_certificate.site[0].arn : null
    cloudfront_default_certificate = var.use_custom_domain ? false : true
    ssl_support_method             = var.use_custom_domain ? "sni-only" : null
    minimum_protocol_version       = "TLSv1.2_2021"
  }

  origin {
    domain_name = aws_s3_bucket_website_configuration.frontend.website_endpoint
    origin_id   = "S3-${aws_s3_bucket.frontend.id}"

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "http-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  enabled             = true
  is_ipv6_enabled     = true
  default_root_object = "index.html"
  tags                = local.common_tags

  default_cache_behavior {
    allowed_methods  = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
    cached_methods   = ["GET", "HEAD"]
    target_origin_id = "S3-${aws_s3_bucket.frontend.id}"

    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    viewer_protocol_policy     = "redirect-to-https"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.frontend.id
    min_ttl                    = 0
    default_ttl                = 3600
    max_ttl                    = 86400
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }
}

# Optional: Custom domain configuration (only created when use_custom_domain = true)
data "aws_route53_zone" "root" {
  count        = var.use_custom_domain ? 1 : 0
  name         = var.root_domain
  private_zone = false
}

resource "aws_acm_certificate" "site" {
  count                     = var.use_custom_domain ? 1 : 0
  provider                  = aws.eu_north_1
  domain_name               = var.root_domain
  subject_alternative_names = ["www.${var.root_domain}"]
  validation_method         = "DNS"
  lifecycle { create_before_destroy = true }
  tags = local.common_tags
}

resource "aws_route53_record" "site_validation" {
  for_each = var.use_custom_domain ? {
    for dvo in aws_acm_certificate.site[0].domain_validation_options :
    dvo.domain_name => dvo
  } : {}

  zone_id = data.aws_route53_zone.root[0].zone_id
  name    = each.value.resource_record_name
  type    = each.value.resource_record_type
  ttl     = 300
  records = [each.value.resource_record_value]
}

resource "aws_acm_certificate_validation" "site" {
  count           = var.use_custom_domain ? 1 : 0
  provider        = aws.eu_north_1
  certificate_arn = aws_acm_certificate.site[0].arn
  validation_record_fqdns = [
    for r in aws_route53_record.site_validation : r.fqdn
  ]
}

resource "aws_route53_record" "alias_root" {
  count   = var.use_custom_domain ? 1 : 0
  zone_id = data.aws_route53_zone.root[0].zone_id
  name    = var.root_domain
  type    = "A"

  alias {
    name                   = aws_cloudfront_distribution.main.domain_name
    zone_id                = aws_cloudfront_distribution.main.hosted_zone_id
    evaluate_target_health = false
  }
}

resource "aws_route53_record" "alias_root_ipv6" {
  count   = var.use_custom_domain ? 1 : 0
  zone_id = data.aws_route53_zone.root[0].zone_id
  name    = var.root_domain
  type    = "AAAA"

  alias {
    name                   = aws_cloudfront_distribution.main.domain_name
    zone_id                = aws_cloudfront_distribution.main.hosted_zone_id
    evaluate_target_health = false
  }
}

resource "aws_route53_record" "alias_www" {
  count   = var.use_custom_domain ? 1 : 0
  zone_id = data.aws_route53_zone.root[0].zone_id
  name    = "www.${var.root_domain}"
  type    = "A"

  alias {
    name                   = aws_cloudfront_distribution.main.domain_name
    zone_id                = aws_cloudfront_distribution.main.hosted_zone_id
    evaluate_target_health = false
  }
}

resource "aws_route53_record" "alias_www_ipv6" {
  count   = var.use_custom_domain ? 1 : 0
  zone_id = data.aws_route53_zone.root[0].zone_id
  name    = "www.${var.root_domain}"
  type    = "AAAA"

  alias {
    name                   = aws_cloudfront_distribution.main.domain_name
    zone_id                = aws_cloudfront_distribution.main.hosted_zone_id
    evaluate_target_health = false
  }
}
