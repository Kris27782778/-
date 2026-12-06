"""System 2 每個請求都會經過的兩件事：速率限制與請求紀錄。

速率限制存在記憶體，後端重啟就歸零；只跑一個後端行程的 Demo 夠用。
要跑多個行程時要改存 Redis 之類的共用儲存，否則每個行程各算各的。
"""

import logging
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.core.security import COOKIE_NAME, read_user_id
from app.services.system2.errors import BusinessError

logger = logging.getLogger("app.request")

WINDOW_SECONDS = 60.0


class RateLimited(BusinessError):
    http_status = 429
    code = "rate_limited"


class RateLimiter:
    """滑動視窗：記錄每個 key 最近 60 秒內的請求時間，超過上限就拒絕。"""

    def __init__(self, settings: Settings, clock: Callable[[], float] = time.monotonic) -> None:
        self._settings = settings
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int) -> float | None:
        """記一次請求。沒超過回傳 None；超過回傳要等幾秒。"""
        now = self._clock()
        with self._lock:
            if len(self._hits) > 10_000:
                # 清掉一分鐘內沒有請求的 key，避免記憶體一直長大
                self._hits = {
                    k: v for k, v in self._hits.items() if v and now - v[-1] < WINDOW_SECONDS
                }
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= limit:
                return WINDOW_SECONDS - (now - hits[0])
            hits.append(now)
            return None

    def key_for(self, request: Request) -> str:
        """有登入依使用者計算（換網路也一樣），沒登入依 IP。"""
        token = request.cookies.get(COOKIE_NAME)
        user_id = read_user_id(token, self._settings.jwt_secret) if token else None
        if user_id is not None:
            return f"user:{user_id}"
        return f"ip:{client_ip(request)}"

    def check_login(self, request: Request) -> None:
        wait = self.hit(f"login:{client_ip(request)}", self._settings.login_rate_limit_per_minute)
        if wait is not None:
            raise RateLimited("登入嘗試次數太多，請稍後再試", retry_after=wait)

    def check_quote_link(self, request: Request) -> None:
        """確認連結的查詢與確認：依使用者限制，避免有人一直換 token 猜連結。"""
        limit = self._settings.quote_link_rate_limit_per_minute
        wait = self.hit(f"quote-link:{self.key_for(request)}", limit)
        if wait is not None:
            raise RateLimited("開啟連結的次數太多，請稍後再試", retry_after=wait)

    def check_register(self, request: Request) -> None:
        limit = self._settings.register_rate_limit_per_minute
        wait = self.hit(f"register:{client_ip(request)}", limit)
        if wait is not None:
            raise RateLimited("註冊次數太多，請稍後再試", retry_after=wait)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _error_response(error: BusinessError) -> JSONResponse:
    # 只回傳 code 與 message；detail 可能含內部資料，不送給前端
    response = JSONResponse({"code": error.code, "message": error.message}, error.http_status)
    retry_after = error.detail.get("retry_after")
    if retry_after is not None:
        response.headers["Retry-After"] = str(max(1, round(retry_after)))
    return response


def install(app: FastAPI, settings: Settings) -> None:
    if not logger.handlers:
        # uvicorn 只設定自己的 logger，這裡讓請求紀錄也印到終端機
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [request] %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)

    limiter = RateLimiter(settings)
    app.state.rate_limiter = limiter

    @app.exception_handler(BusinessError)
    async def business_error_handler(_request: Request, error: BusinessError) -> JSONResponse:
        # 商業規則的例外依種類轉成 HTTP 狀態碼：403 沒權限、404 找不到、409 狀態不對、422 輸入錯誤
        return _error_response(error)

    @app.middleware("http")
    async def rate_limit(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.method != "OPTIONS" and request.url.path != "/api/health":
            wait = limiter.hit(limiter.key_for(request), settings.rate_limit_per_minute)
            if wait is not None:
                return _error_response(RateLimited("請求太頻繁，請稍後再試", retry_after=wait))
        return await call_next(request)

    @app.middleware("http")
    async def request_log(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # 只記錄路徑，不記錄 query string、請求內容與 cookie，避免密碼、token 進到紀錄
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            logger.info(
                "%s %s status=%s user=%s ip=%s %.0fms",
                request.method,
                request.url.path,
                status,
                getattr(request.state, "user_id", "-"),
                client_ip(request),
                (time.perf_counter() - start) * 1000,
            )
