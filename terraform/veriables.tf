variable "project_name" {
  description = "Name prefix for all resources"
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9-]+$", var.project_name))
    error_message = "Project name must contain only lowercase letters, numbers, and hyphens."
  }
}

variable "environment" {
  description = "Environment name (dev, test, prod)"
  type        = string
  validation {
    condition     = contains(["dev", "test", "prod"], var.environment)
    error_message = "Environment must be one of: dev, test, prod."
  }
}

variable "openrouter_model" {
  description = "OpenRouter model ID, with its date: one exact version"
  type        = string
  default     = "openai/gpt-6.1-terra-20261026"
}

variable "openrouter_reasoning_effort" {
  description = "Reasoning effort for the model (minimal, low, medium, high)"
  type        = string
  default     = "low"
}

variable "lambda_timeout" {
  description = "Lambda function timeout in seconds"
  type        = number
  default     = 60
}

variable "lambda_memory" {
  description = "Memory of the streaming Lambda in MB. It uses about 160; 1024 and 1769 didn't make it start faster (measured 2026-12-25)."
  type        = number
  default     = 512
}

variable "image_uri" {
  description = "Backend image in ECR, pinned by digest (...@sha256:...). scripts/deploy.sh builds and pushes it, then passes it here."
  type        = string
}

variable "api_throttle_burst_limit" {
  description = "API Gateway throttle burst limit"
  type        = number
  default     = 10
}

variable "api_throttle_rate_limit" {
  description = "API Gateway throttle rate limit"
  type        = number
  default     = 5
}

variable "use_custom_domain" {
  description = "Attach a custom domain to CloudFront"
  type        = bool
  default     = false
}

variable "root_domain" {
  description = "Apex domain name, e.g. mydomain.com"
  type        = string
  default     = ""
}

variable "langfuse_public_key" {
  description = "Public key of the Langfuse project for the traces. Empty: no traces"
  type        = string
  default     = ""
}

variable "release" {
  description = "Commit that is deployed, shown in every trace. Set by the deploy script"
  type        = string
  default     = ""
}
