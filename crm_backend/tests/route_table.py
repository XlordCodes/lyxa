# tests/route_table.py
"""
The app's routes, with the path each one is actually served at.

FastAPI 0.168 stopped copying an included router's routes into `app.routes`.
An include is now one entry that wraps the router it included, and the routes
inside it keep their router-relative paths. A test that walks `app.routes` and
reads `route.path` therefore sees the include and none of the routes in it, and
a test that walked it before this change would have reported every route as
missing rather than passing by accident.

This walks the nesting and puts each include's prefix back, so the callers see
the same (path, route) pairs they saw before.
"""

from fastapi.routing import APIRoute

from app.main import app


def _walk(routes, prefix: str):
    for route in routes:
        include = getattr(route, "include_context", None)
        original = getattr(route, "original_router", None)
        if include is not None and original is not None:
            yield from _walk(original.routes, prefix + include.prefix)
        elif isinstance(route, APIRoute):
            yield prefix + route.path, route


def app_routes() -> list[tuple[str, APIRoute]]:
    """Every API route in the app, as (served path, route)."""
    return list(_walk(app.routes, ""))
