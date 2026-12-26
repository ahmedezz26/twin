"""API Gateway only lets through what terraform/streaming.tf lists. That list and the backend must fit together.

A route missing there works on the laptop and in every other test, but gives a 403 on the live site.
"""

import re
from pathlib import Path

from fastapi.routing import APIRoute

from server import app

STREAMING_TF = Path(__file__).parents[2] / "terraform" / "streaming.tf"

# Deliberately not public: /chat is only for the evals, / shows the backend's settings
PRIVATE = {"GET /", "POST /chat"}


def public_routes() -> set[str]:
    """The keys of api_routes, such as "POST /chat/stream" """
    routes = set(re.findall(r'^\s*"([A-Z]+ /\S*)"\s*=\s*\{', STREAMING_TF.read_text(), flags=re.MULTILINE))
    assert routes, "no routes found: has the list in streaming.tf changed its form?"
    return routes


def backend_routes() -> set[str]:
    """Our own endpoints, without the ones FastAPI adds, such as /docs"""
    endpoints = [route for route in app.routes if isinstance(route, APIRoute)]
    return {f"{method} {endpoint.path}" for endpoint in endpoints for method in endpoint.methods or ()}


def test_every_route_is_either_public_or_private_on_purpose():
    listed = {route for route in public_routes() if not route.startswith("OPTIONS ")}

    assert listed == backend_routes() - PRIVATE


def test_the_browser_can_ask_permission_for_every_address_the_page_uses():
    not_from_the_page = {"/telegram-webhook", "/health"}  # Telegram, and a plain GET that needs no permission
    addresses = {route.split()[1] for route in public_routes()} - not_from_the_page

    assert {f"OPTIONS {address}" for address in addresses} <= public_routes()
