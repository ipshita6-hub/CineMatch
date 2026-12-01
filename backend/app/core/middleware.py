"""Error middleware that keeps CORS headers on 500 responses.

Starlette builds its stack as

    ServerErrorMiddleware > [user middleware] > ExceptionMiddleware > router

and `ServerErrorMiddleware` is *unconditionally* outermost: `Starlette.add_middleware`
inserts user middleware at index 0, but the server-error layer is prepended afterwards
by `build_middleware_stack`. A handler registered with `@app.exception_handler(Exception)`
is pulled out and used as that layer's handler.

The consequence is the bug this file exists to fix: an unhandled exception propagates
*past* `CORSMiddleware`, so the 500 that comes back was never produced by it and carries
no `Access-Control-Allow-Origin`. The browser then reports a CORS failure, which sends
you looking at an allow-list that was correct all along.

Reordering does not help - the response has to be *generated below* CORS so that it
travels back out through it. That is what this middleware does: it converts an exception
into a real response at a point inside the CORS layer.

Written as pure ASGI rather than `BaseHTTPMiddleware` because the latter spawns a task
group and a memory stream per request, which is real overhead on a 0.1 CPU instance.
"""

from __future__ import annotations

import logging

import anyio
from fastapi import status
from fastapi.responses import JSONResponse

logger = logging.getLogger("movierec")


class CatchAllErrorsMiddleware:
    """Turn any uncaught exception into a 500 that still passes through CORS."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def tracking_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except anyio.get_cancelled_exc_class():
            # The client went away. Not an error, and swallowing it would break
            # structured concurrency.
            raise
        except Exception:
            logger.exception(
                "unhandled error on %s %s",
                scope.get("method", "?"), scope.get("path", "?"),
            )
            if response_started:
                # Headers are already on the wire; nothing useful left to send.
                raise
            response = JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={"error": "internal_error",
                         "detail": "An unexpected error occurred. The incident has been logged."},
            )
            await response(scope, receive, send)
