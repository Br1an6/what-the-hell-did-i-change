"""Built-in realistic demo walkthrough for `wthdic demo`."""

from __future__ import annotations

from wthdic.models import Diagram, DiagramEdge, DiagramNode, Walkthrough, WalkthroughStep


def get_demo_walkthrough() -> Walkthrough:
    """Return a realistic multi-file API rate-limiting walkthrough."""
    return Walkthrough(
        title="Add Sliding-Window Rate Limiting to Public API",
        diagram=Diagram(
            nodes=[
                DiagramNode(
                    id="config",
                    label="Rate Limit Config",
                    file_hint="src/config/settings.py",
                ),
                DiagramNode(
                    id="store",
                    label="Sliding Window Store",
                    file_hint="src/cache/rate_store.py",
                ),
                DiagramNode(
                    id="middleware",
                    label="HTTP Middleware",
                    file_hint="src/api/middleware.py",
                ),
                DiagramNode(
                    id="app",
                    label="API App Wiring",
                    file_hint="src/api/app.py",
                ),
                DiagramNode(
                    id="tests",
                    label="Integration Tests",
                    file_hint="tests/test_rate_limit.py",
                ),
            ],
            edges=[
                DiagramEdge(source="config", target="store", label="limits"),
                DiagramEdge(source="store", target="middleware", label="allow / retry"),
                DiagramEdge(source="middleware", target="app", label="429 & headers"),
                DiagramEdge(source="app", target="tests", label="verified"),
            ],
        ),
        steps=[
            WalkthroughStep(
                id=1,
                title="Add configurable rate-limit thresholds and Redis key prefix",
                active_node="config",
                file_path="src/config/settings.py",
                diff_hunk="""--- a/src/config/settings.py
+++ b/src/config/settings.py
@@ -18,6 +18,12 @@ class Settings(BaseSettings):
     redis_url: str = "redis://localhost:6379/0"
     request_timeout_seconds: float = 10.0
 
+    # Sliding-window rate limiting
+    rate_limit_enabled: bool = True
+    rate_limit_requests: int = 120
+    rate_limit_window_seconds: int = 60
+    rate_limit_key_prefix: str = "rl:v1:"
+
     model_config = SettingsConfigDict(env_prefix="API_")
""",
                explanation=[
                    (
                        "Introduces four environment-backed settings so ops can tune "
                        "traffic limits without redeploying."
                    ),
                    "Defaults to 120 requests per 60-second rolling window per client key.",
                    (
                        "Adds a versioned Redis key prefix (`rl:v1:`) to avoid collisions "
                        "with existing cache entries."
                    ),
                ],
                example=(
                    "Set API_RATE_LIMIT_REQUESTS=60 in staging to halve the default "
                    "120 req/min cap without touching code or redeploying."
                ),
                narration=(
                    "First, we added rate limiting knobs to the application settings. "
                    "By default, each client gets one hundred twenty requests every sixty seconds, "
                    "and operators can toggle or tune those limits through environment variables."
                ),
            ),
            WalkthroughStep(
                id=2,
                title="Implement atomic sliding-window counter in Redis store",
                active_node="store",
                file_path="src/cache/rate_store.py",
                diff_hunk="""--- /dev/null
+++ b/src/cache/rate_store.py
@@ -0,0 +1,34 @@
+from dataclasses import dataclass
+import time
+
+@dataclass(frozen=True)
+class RateLimitDecision:
+    allowed: bool
+    remaining: int
+    retry_after_seconds: int
+
+class SlidingWindowStore:
+    def __init__(self, redis_client, limit: int, window_seconds: int, prefix: str):
+        self._redis = redis_client
+        self._limit = limit
+        self._window = window_seconds
+        self._prefix = prefix
+
+    async def check(self, client_id: str) -> RateLimitDecision:
+        now = time.time()
+        cutoff = now - self._window
+        key = f"{self._prefix}{client_id}"
+        pipe = self._redis.pipeline(transaction=True)
+        pipe.zremrangebyscore(key, 0, cutoff)
+        pipe.zadd(key, {f"{now}": now})
+        pipe.zcard(key)
+        pipe.expire(key, self._window)
+        _, _, count, _ = await pipe.execute()
+        allowed = count <= self._limit
+        remaining = max(0, self._limit - count)
+        retry_after = 0 if allowed else self._window
+        return RateLimitDecision(allowed, remaining, retry_after)
""",
                explanation=[
                    (
                        "Creates a dedicated `SlidingWindowStore` backed by a Redis sorted "
                        "set (`ZSET`) inside a single transaction."
                    ),
                    (
                        "Prunes expired timestamps older than the rolling window before "
                        "counting active requests, preventing burst spikes at boundaries."
                    ),
                    (
                        "Returns an immutable `RateLimitDecision` containing allowance "
                        "status, remaining quota, and retry delay."
                    ),
                ],
                example=(
                    "With a limit of 2 per 60s, Alice's calls at t=1s and t=4s both "
                    "pass (remaining: 1, then 0). A 3rd call at t=10s is blocked "
                    "(retry_after: 60), and once t=62s passes the t=1s entry drops off."
                ),
                narration=(
                    "Next, we built a sliding window store on top of Redis sorted sets. "
                    "Each check atomically trims expired timestamps, records the new request, "
                    "and returns whether the caller is allowed along with their remaining quota."
                ),
            ),
            WalkthroughStep(
                id=3,
                title="Enforce quota in HTTP middleware and emit standard headers",
                active_node="middleware",
                file_path="src/api/middleware.py",
                diff_hunk="""--- a/src/api/middleware.py
+++ b/src/api/middleware.py
@@ -1,6 +1,7 @@
 from starlette.middleware.base import BaseHTTPMiddleware
-from starlette.requests import Request
+from starlette.requests import Request
+from starlette.responses import JSONResponse
 
+class RateLimitMiddleware(BaseHTTPMiddleware):
+    def __init__(self, app, store, exempt_paths: set[str] | None = None):
+        super().__init__(app)
+        self._store = store
+        self._exempt = exempt_paths or {"/health", "/metrics"}
+
+    async def dispatch(self, request: Request, call_next):
+        if request.url.path in self._exempt:
+            return await call_next(request)
+
+        client_id = request.headers.get("X-API-Key") or request.client.host
+        decision = await self._store.check(client_id)
+        if not decision.allowed:
+            return JSONResponse(
+                {"error": "rate_limit_exceeded"},
+                status_code=429,
+                headers={"Retry-After": str(decision.retry_after_seconds)},
+            )
+
+        response = await call_next(request)
+        response.headers["X-RateLimit-Remaining"] = str(decision.remaining)
+        return response
""",
                explanation=[
                    (
                        "Intercepts incoming requests and keys quotas by API key first, "
                        "falling back to client IP."
                    ),
                    (
                        "Exempts `/health` and `/metrics` so orchestrator liveness probes "
                        "are never throttled."
                    ),
                    (
                        "Returns HTTP `429 Too Many Requests` with `Retry-After` when "
                        "exhausted, and attaches `X-RateLimit-Remaining` on allowed calls."
                    ),
                ],
                example=(
                    "Alice sends GET /v1/items with X-API-Key: alice. Calls 1-2 return "
                    "200 with X-RateLimit-Remaining: 1 -> 0; call 3 returns 429 with "
                    "Retry-After: 60, while GET /health still returns 200."
                ),
                narration=(
                    "In the HTTP middleware layer, every non health-check request is checked "
                    "against the store using the caller's API key or IP address. "
                    "Over-limit clients immediately receive a four twenty nine response with "
                    "a Retry After header, while allowed responses expose how many requests "
                    "remain."
                ),
            ),
            WalkthroughStep(
                id=4,
                title="Wire middleware into FastAPI application startup",
                active_node="app",
                file_path="src/api/app.py",
                diff_hunk="""--- a/src/api/app.py
+++ b/src/api/app.py
@@ -4,11 +4,23 @@ from fastapi import FastAPI
 from src.api.routes import router
+from src.api.middleware import RateLimitMiddleware
+from src.cache.rate_store import SlidingWindowStore
 from src.config.settings import Settings
 
 def create_app(settings: Settings | None = None) -> FastAPI:
     cfg = settings or Settings()
     app = FastAPI(title="Public API")
+    if cfg.rate_limit_enabled:
+        store = SlidingWindowStore(
+            redis_client=build_redis(cfg.redis_url),
+            limit=cfg.rate_limit_requests,
+            window_seconds=cfg.rate_limit_window_seconds,
+            prefix=cfg.rate_limit_key_prefix,
+        )
+        app.add_middleware(RateLimitMiddleware, store=store)
     app.include_router(router)
     return app
""",
                explanation=[
                    (
                        "Instantiates `SlidingWindowStore` from the loaded `Settings` and "
                        "registers `RateLimitMiddleware` on the FastAPI app."
                    ),
                    (
                        "Guards registration behind `cfg.rate_limit_enabled` so local dev "
                        "or load tests can disable throttling cleanly."
                    ),
                ],
                narration=(
                    "Now we wire everything together in the application factory. "
                    "When rate limiting is enabled in settings, the app spins up the sliding "
                    "window store and attaches the middleware right before mounting the API "
                    "routes."
                ),
            ),
            WalkthroughStep(
                id=5,
                title="Verify 429 rejection, remaining headers, and health exemptions",
                active_node="tests",
                file_path="tests/test_rate_limit.py",
                diff_hunk="""--- /dev/null
+++ b/tests/test_rate_limit.py
@@ -0,0 +1,28 @@
+import pytest
+from httpx import AsyncClient
+
+@pytest.mark.asyncio
+async def test_enforces_limit_and_exempts_health(app_with_limit_two):
+    async with AsyncClient(app=app_with_limit_two, base_url="http://test") as client:
+        r1 = await client.get("/v1/items", headers={"X-API-Key": "alice"})
+        r2 = await client.get("/v1/items", headers={"X-API-Key": "alice"})
+        r3 = await client.get("/v1/items", headers={"X-API-Key": "alice"})
+
+        assert r1.status_code == 200
+        assert r1.headers["X-RateLimit-Remaining"] == "1"
+        assert r2.status_code == 200
+        assert r2.headers["X-RateLimit-Remaining"] == "0"
+        assert r3.status_code == 429
+        assert int(r3.headers["Retry-After"]) > 0
+
+        health = await client.get("/health", headers={"X-API-Key": "alice"})
+        assert health.status_code == 200
""",
                explanation=[
                    (
                        "Adds an async integration test verifying quota decrements on "
                        "consecutive calls."
                    ),
                    (
                        "Confirms the third request past a limit of 2 returns `429` with "
                        "a positive `Retry-After` header."
                    ),
                    (
                        "Ensures `/health` still returns `200` even after the client has "
                        "exhausted its API quota."
                    ),
                ],
                example=(
                    "Runs 3 back-to-back GET /v1/items calls against a test app capped "
                    "at 2 requests, asserting 200 -> 200 -> 429 and a final 200 on /health."
                ),
                narration=(
                    "Finally, we added an integration test that sends three requests against "
                    "a limit of two. "
                    "It verifies the remaining count header ticks down to zero, the third "
                    "call gets rejected with a four twenty nine, and the health endpoint "
                    "stays reachable."
                ),
            ),
        ],
    )
