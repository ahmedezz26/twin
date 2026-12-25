# The streaming backend: the Docker image on Lambda, behind a REST API that passes answers on piece by piece.
# Runs next to the older zip Lambda + HTTP API in main.tf until those are removed.

locals {
  # Only these reach the backend. No catch-all route: /conversation/{id} has no login yet and must stay private.
  api_routes = {
    "POST /chat/stream"      = { resource = aws_api_gateway_resource.chat_stream.id, method = "POST" }
    "OPTIONS /chat/stream"   = { resource = aws_api_gateway_resource.chat_stream.id, method = "OPTIONS" } # the browser asks permission first (CORS)
    "GET /health"            = { resource = aws_api_gateway_resource.health.id, method = "GET" }
    "POST /telegram-webhook" = { resource = aws_api_gateway_resource.telegram_webhook.id, method = "POST" }
  }
}

resource "aws_lambda_function" "backend" {
  function_name = "${local.name_prefix}-backend"
  role          = aws_iam_role.lambda_role.arn
  package_type  = "Image"
  image_uri     = var.image_uri
  architectures = ["x86_64"]
  timeout       = var.lambda_timeout
  memory_size   = var.lambda_memory
  tags          = local.common_tags

  environment {
    variables = merge(local.backend_environment, {
      # Lambda Web Adapter passes each piece on at once; must match response_transfer_mode below
      AWS_LWA_INVOKE_MODE = "response_stream"
    })
  }
}

resource "aws_api_gateway_rest_api" "main" {
  name = "${local.name_prefix}-rest-api"
  tags = local.common_tags

  endpoint_configuration {
    types = ["REGIONAL"]
  }
}

# The addresses, built up one path part at a time: /chat, then /chat/stream
resource "aws_api_gateway_resource" "chat" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_rest_api.main.root_resource_id
  path_part   = "chat"
}

resource "aws_api_gateway_resource" "chat_stream" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_resource.chat.id
  path_part   = "stream"
}

resource "aws_api_gateway_resource" "health" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_rest_api.main.root_resource_id
  path_part   = "health"
}

resource "aws_api_gateway_resource" "telegram_webhook" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_rest_api.main.root_resource_id
  path_part   = "telegram-webhook"
}

resource "aws_api_gateway_method" "backend" {
  for_each = local.api_routes

  rest_api_id   = aws_api_gateway_rest_api.main.id
  resource_id   = each.value.resource
  http_method   = each.value.method
  authorization = "NONE" # public website; the webhook checks Telegram's secret itself
}

resource "aws_api_gateway_integration" "backend" {
  for_each = local.api_routes

  rest_api_id             = aws_api_gateway_rest_api.main.id
  resource_id             = each.value.resource
  http_method             = aws_api_gateway_method.backend[each.key].http_method
  type                    = "AWS_PROXY"
  integration_http_method = "POST" # how API Gateway calls Lambda, whatever the visitor's method is
  uri                     = aws_lambda_function.backend.response_streaming_invoke_arn
  response_transfer_mode  = "STREAM"
  timeout_milliseconds    = var.lambda_timeout * 1000
}

# A REST API only changes for visitors when a new deployment is made: make one whenever the routes change
resource "aws_api_gateway_deployment" "main" {
  rest_api_id = aws_api_gateway_rest_api.main.id

  # Only what we write ourselves: AWS fills in other fields later, which would look like a change every time
  triggers = {
    routes = sha1(jsonencode({
      routes = local.api_routes
      integrations = {
        for route, i in aws_api_gateway_integration.backend : route => [i.type, i.uri, i.response_transfer_mode, i.timeout_milliseconds]
      }
      authorization = { for route, m in aws_api_gateway_method.backend : route => m.authorization }
    }))
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_api_gateway_stage" "main" {
  rest_api_id   = aws_api_gateway_rest_api.main.id
  deployment_id = aws_api_gateway_deployment.main.id
  stage_name    = var.environment
  tags          = local.common_tags
}

# The guard at the door: the same limits as before
resource "aws_api_gateway_method_settings" "throttling" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  stage_name  = aws_api_gateway_stage.main.stage_name
  method_path = "*/*"

  settings {
    throttling_burst_limit = var.api_throttle_burst_limit
    throttling_rate_limit  = var.api_throttle_rate_limit
  }
}

# Lets this REST API, and nothing else, call the Lambda
resource "aws_lambda_permission" "rest_api" {
  statement_id  = "AllowExecutionFromRestApi"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.backend.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.main.execution_arn}/*/*"
}
