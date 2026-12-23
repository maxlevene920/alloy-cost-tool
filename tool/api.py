"""HTTP API on this computer only. Run: python api.py  (http://127.0.0.1:8765)

No login or rate limit. Add both before you expose it to a network.
"""
import json

import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

import sourcing
import trace_log

MAX_BYTES = 100_000


def endpoint(name, function):
    async def handle(request):
        body = await request.body()
        if len(body) > MAX_BYTES:
            return JSONResponse({"error": "Request is too large"}, 413)
        try:
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("Send a JSON object")
            return JSONResponse(trace_log.call("http", name, function, data))
        except (ValueError, TypeError) as error:
            return JSONResponse({"error": str(error)}, 400)
    return handle


app = Starlette(routes=[
    Route("/v1/evaluate", endpoint("evaluate", sourcing.evaluate), methods=["POST"]),
    Route("/v1/compare", endpoint("compare", lambda **d: {"results": sourcing.compare(**d)}), methods=["POST"]),
])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8765)
