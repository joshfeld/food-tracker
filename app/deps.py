from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.config import get_settings

_jinja = Jinja2Templates(directory="app/templates")


class _TemplateProxy:
    """Tiny compatibility shim: accept either old (name, ctx) or new (request, name, ctx)
    signature for TemplateResponse, so the routers can keep their existing call style.
    The context dict is expected to contain `request` under the old style.
    """

    def TemplateResponse(self, *args: Any, **kwargs: Any):
        # New style: (request, name, context)
        if args and isinstance(args[0], Request):
            return _jinja.TemplateResponse(*args, **kwargs)
        # Old style: (name, context) — pull request out of the context dict
        name, context = args[0], args[1]
        request = context.get("request")
        return _jinja.TemplateResponse(request, name, context, **kwargs)


templates = _TemplateProxy()


def today_local() -> date:
    tz = ZoneInfo(get_settings().tz)
    return datetime.now(tz).date()


def is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"
