# The streaming backend: the Docker image on Lambda, behind a REST API that passes answers on piece by piece.

locals {
  # Only these reach the backend, everything else gets a 403. No catch-all route: /chat and /docs stay private.
  # Who may see which chat is decided by the backend (auth.py). OPTIONS: the browser asks permission first (CORS).
  # backend/tests/test_routes.py compares this list with the backend.
  api_routes = {
    "POST /chat/stream"      = { resource = aws_api_gateway_resource.chat_stream.id, method = "POST" }
    "OPTIONS /chat/stream"   = { resource = aws_api_gateway_resource.chat_stream.id, method = "OPTIONS" }
    "GET /health"            = { resource = aws_api_gateway_resource.health.id, method = "GET" }
    "POST /telegram-webhook" = { resource = aws_api_gateway_resource.telegram_webhook.id, method = "POST" }

    # A thumb up or down on an answer
    "POST /feedback"    = { resource = aws_api_gateway_resource.feedback.id, method = "POST" }
    "OPTIONS /feedback" = { resource = aws_api_gateway_resource.feedback.id, method = "OPTIONS" }

    # Signing in and out
    "POST /session"    = { resource = aws_api_gateway_resource.session.id, method = "POST" }
    "DELETE /session"  = { resource = aws_api_gateway_resource.session.id, method = "DELETE" }
    "OPTIONS /session" = { resource = aws_api_gateway_resource.session.id, method = "OPTIONS" }

    # A signed-in user's own chats
    "GET /conversations"                             = { resource = aws_api_gateway_resource.conversations.id, method = "GET" }
    "OPTIONS /conversations"                         = { resource = aws_api_gateway_resource.conversations.id, method = "OPTIONS" }
    "GET /conversations/{conversation_id}"           = { resource = aws_api_gateway_resource.conversation.id, method = "GET" }
    "DELETE /conversations/{conversation_id}"        = { resource = aws_api_gateway_resource.conversation.id, method = "DELETE" }
    "OPTIONS /conversations/{conversation_id}"       = { resource = aws_api_gateway_resource.conversation.id, method = "OPTIONS" }
    "POST /conversations/{conversation_id}/claim"    = { resource = aws_api_gateway_resource.claim.id, method = "POST" }
    "OPTIONS /conversations/{conversation_id}/claim" = { resource = aws_api_gateway_resource.claim.id, method = "OPTIONS" }
  }
}

# What the backend prints. Without this, AWS creates the group itself and keeps every line forever
resource "aws_cloudwatch_log_group" "backend" {
  name              = "/aws/lambda/${local.name_prefix}-backend"
  retention_in_days = 30
  tags              = local.common_tags
}

# Only for the next deploy: AWS has already created the group of the live twin. Delete this block afterwards
import {
  to = aws_cloudwatch_log_group.backend
  id = "/aws/lambda/twin-dev-backend"
}

resource "aws_lambda_function" "backend" {
  depends_on = [aws_cloudwatch_log_group.backend] # or the first start creates the group before Terraform does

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

resource "aws_api_gateway_resource" "feedback" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_rest_api.main.root_resource_id
  path_part   = "feedback"
}

resource "aws_api_gateway_resource" "session" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_rest_api.main.root_resource_id
  path_part   = "session"
}

resource "aws_api_gateway_resource" "conversations" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_rest_api.main.root_resource_id
  path_part   = "conversations"
}

# The braces mean "any value here": the id of one chat
resource "aws_api_gateway_resource" "conversation" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_resource.conversations.id
  path_part   = "{conversation_id}"
}

resource "aws_api_gateway_resource" "claim" {
  rest_api_id = aws_api_gateway_rest_api.main.id
  parent_id   = aws_api_gateway_resource.conversation.id
  path_part   = "claim"
}

resource "aws_api_gateway_method" "backend" {
  for_each = local.api_routes

  rest_api_id   = aws_api_gateway_rest_api.main.id
  resource_id   = each.value.resource
  http_method   = each.value.method
  authorization = "NONE" # public website; the backend checks sessions and Telegram's secret itself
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
