"""System 2 登入與共用機制：login／me／logout、角色檢查、錯誤格式、速率限制、請求紀錄。"""

import logging
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.system2.deps import SellerUser
from app.api.system2.middleware import RateLimiter
from app.core.config import Settings
from app.core.security import ALGORITHM, COOKIE_NAME, create_token
from app.db_system2 import System2Base, get_db, make_engine
from app.main import create_app
from app.seed_system2 import DEMO_PASSWORD, _base_data
from app.services.system2.errors import InvalidTransition

SECRET = "test-secret-only-for-pytest-000000"


def _settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        agent_mode="system2",
        system2_auto_seed=False,
        jwt_secret=SECRET,
        **overrides,
    )


@pytest.fixture
def make_client(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'api.db').as_posix()}")
    System2Base.metadata.create_all(engine)
    with Session(bind=engine) as db:
        _base_data(db)
        db.commit()

    def override_db():
        db = Session(bind=engine, expire_on_commit=False)
        try:
            yield db
        finally:
            db.close()

    def factory(**overrides) -> TestClient:
        app = create_app(_settings(**overrides))
        app.dependency_overrides[get_db] = override_db

        # 只給測試用的路由：確認角色檢查與錯誤格式
        @app.get("/api/_test/seller-only")
        def seller_only(user: SellerUser) -> dict[str, int]:
            return {"id": user.id}

        @app.get("/api/_test/business-error")
        def business_error() -> None:
            raise InvalidTransition("待審核的訂單不能直接改成已到貨", internal_cost=999)

        return TestClient(app)

    yield factory
    engine.dispose()


@pytest.fixture
def client(make_client) -> TestClient:
    return make_client()


def _login(client: TestClient, username: str, password: str = DEMO_PASSWORD):
    return client.post("/api/auth/login", json={"username": username, "password": password})


# ─────────────────────────── 登入 ───────────────────────────


def test_login_sets_httponly_cookie_and_returns_user(client):
    res = _login(client, "customer1")

    assert res.status_code == 200
    assert res.json() == {"id": res.json()["id"], "name": "王小安", "role": "customer"}
    set_cookie = res.headers["set-cookie"].lower()
    assert f"{COOKIE_NAME}=" in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    # token 不出現在回應內容裡，前端 JavaScript 拿不到
    assert "token" not in res.text


def test_me_returns_logged_in_user(client):
    _login(client, "admin")

    res = client.get("/api/auth/me")

    assert res.status_code == 200
    assert res.json()["role"] == "seller"


@pytest.mark.parametrize(
    ("username", "password"),
    [("customer1", "wrong-password"), ("nobody", DEMO_PASSWORD)],
)
def test_login_failure_does_not_reveal_which_part_is_wrong(client, username, password):
    res = _login(client, username, password)

    assert res.status_code == 401
    assert res.json() == {"code": "not_authenticated", "message": "帳號或密碼錯誤"}
    assert "set-cookie" not in res.headers


def test_login_rejects_extra_fields(client):
    # 請求不能自己帶角色（憲法第三條第 1 款）
    res = client.post(
        "/api/auth/login",
        json={"username": "customer1", "password": DEMO_PASSWORD, "role": "seller"},
    )
    assert res.status_code == 422


# ─────────────────────────── 401：沒登入或 token 無效 ───────────────────────────


def test_me_without_cookie_is_401(client):
    res = client.get("/api/auth/me")

    assert res.status_code == 401
    assert res.json()["code"] == "not_authenticated"


@pytest.mark.parametrize(
    "token",
    [
        "not-a-jwt",
        create_token(1, "someone-elses-secret-000000000000", 60),  # 別人簽的
        create_token(1, SECRET, -1),  # 已過期
        jwt.encode({"sub": "1"}, SECRET, algorithm=ALGORITHM),  # 沒有到期時間
        create_token(9999, SECRET, 60),  # 使用者不存在
    ],
    ids=["garbage", "wrong-secret", "expired", "no-exp", "unknown-user"],
)
def test_invalid_token_is_401(client, token):
    client.cookies.set(COOKIE_NAME, token)

    assert client.get("/api/auth/me").status_code == 401


def test_unsigned_token_is_rejected(client):
    # 攻擊者把演算法改成 none、自己填 user_id
    header = "eyJhbGciOiJub25lIiwidHlwIjoiSldUIn0"
    exp = int((datetime.now(UTC) + timedelta(hours=1)).timestamp())
    payload = jwt.utils.base64url_encode(f'{{"sub":"1","exp":{exp}}}'.encode()).decode()
    client.cookies.set(COOKIE_NAME, f"{header}.{payload}.")

    assert client.get("/api/auth/me").status_code == 401


def test_logout_clears_cookie(client):
    _login(client, "customer1")

    res = client.post("/api/auth/logout")

    assert res.status_code == 204
    assert client.get("/api/auth/me").status_code == 401


# ─────────────────────────── Demo 快速登入 ───────────────────────────


def test_demo_quick_login_is_off_by_default(client):
    assert client.get("/api/auth/demo-accounts").status_code == 404
    res = client.post("/api/auth/demo-login", json={"username": "admin"})
    assert res.status_code == 404
    assert COOKIE_NAME not in res.cookies
    assert client.get("/api/auth/me").status_code == 401


def test_demo_accounts_lists_seller_first_without_secrets(make_client):
    client = make_client(demo_quick_login=True)
    res = client.get("/api/auth/demo-accounts")
    assert res.status_code == 200
    accounts = res.json()
    assert accounts[0] == {"username": "admin", "name": "Cherry Pick.ver 管理者", "role": "seller"}
    assert [a["username"] for a in accounts[1:]] == ["customer1", "customer2", "customer3"]
    assert all(set(a) == {"username", "name", "role"} for a in accounts)


@pytest.mark.parametrize(("username", "role"), [("admin", "seller"), ("customer2", "customer")])
def test_demo_login_logs_in_without_password(make_client, username, role):
    client = make_client(demo_quick_login=True)
    res = client.post("/api/auth/demo-login", json={"username": username})
    assert res.status_code == 200
    assert res.json()["role"] == role
    assert client.get("/api/auth/me").json()["role"] == role


def test_demo_login_switches_account(make_client):
    client = make_client(demo_quick_login=True)
    client.post("/api/auth/demo-login", json={"username": "customer1"})
    client.post("/api/auth/demo-login", json={"username": "admin"})
    assert client.get("/api/auth/me").json()["role"] == "seller"


def test_demo_login_unknown_user_is_404(make_client):
    client = make_client(demo_quick_login=True)
    res = client.post("/api/auth/demo-login", json={"username": "nobody"})
    assert res.status_code == 404
    assert client.get("/api/auth/me").status_code == 401


def test_demo_login_uses_login_rate_limit(make_client):
    client = make_client(demo_quick_login=True, login_rate_limit_per_minute=2)
    for _ in range(2):
        client.post("/api/auth/demo-login", json={"username": "admin"})
    assert client.post("/api/auth/demo-login", json={"username": "admin"}).status_code == 429


# ─────────────────────────── 403：角色不對 ───────────────────────────


def test_customer_cannot_call_seller_api(client):
    _login(client, "customer1")

    res = client.get("/api/_test/seller-only")

    assert res.status_code == 403
    assert res.json()["code"] == "permission_denied"


def test_seller_can_call_seller_api(client):
    _login(client, "admin")

    assert client.get("/api/_test/seller-only").status_code == 200


def test_seller_api_without_login_is_401_not_403(client):
    assert client.get("/api/_test/seller-only").status_code == 401


# ─────────────────────────── 商業規則錯誤的格式 ───────────────────────────


def test_business_error_maps_to_status_and_hides_detail(client):
    res = client.get("/api/_test/business-error")

    assert res.status_code == 409
    assert res.json() == {
        "code": "invalid_transition",
        "message": "待審核的訂單不能直接改成已到貨",
    }
    assert "999" not in res.text


# ─────────────────────────── 速率限制 ───────────────────────────


def test_login_rate_limit(make_client):
    client = make_client(login_rate_limit_per_minute=3)
    for _ in range(3):
        assert _login(client, "customer1", "wrong").status_code == 401

    res = _login(client, "customer1")  # 就算密碼對也要等

    assert res.status_code == 429
    assert res.json()["code"] == "rate_limited"
    assert int(res.headers["retry-after"]) >= 1


def test_general_rate_limit_counts_per_user(make_client):
    client = make_client(rate_limit_per_minute=3)
    _login(client, "customer1")  # 沒登入前用 IP 計算，這次不算在 user 上
    for _ in range(3):
        assert client.get("/api/auth/me").status_code == 200

    assert client.get("/api/auth/me").status_code == 429
    # 健康檢查不受限制
    assert client.get("/api/health").status_code == 200


def test_rate_limit_window_slides():
    now = [0.0]
    limiter = RateLimiter(_settings(), clock=lambda: now[0])

    assert limiter.hit("k", 2) is None
    assert limiter.hit("k", 2) is None
    assert limiter.hit("k", 2) == pytest.approx(60)
    now[0] = 59.9
    assert limiter.hit("k", 2) is not None
    now[0] = 60.0
    assert limiter.hit("k", 2) is None


def test_429_still_has_cors_headers(make_client):
    client = make_client(rate_limit_per_minute=1)
    headers = {"Origin": "http://localhost:3000"}
    client.get("/api/auth/me", headers=headers)

    res = client.get("/api/auth/me", headers=headers)

    assert res.status_code == 429
    assert res.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert res.headers["access-control-allow-credentials"] == "true"


# ─────────────────────────── 請求紀錄 ───────────────────────────


def test_request_log_has_user_but_no_password_or_token(client, caplog):
    with caplog.at_level(logging.INFO, logger="app.request"):
        res = _login(client, "customer1")
        client.get("/api/auth/me")

    token = res.cookies[COOKIE_NAME]
    user_id = res.json()["id"]
    assert "POST /api/auth/login status=200" in caplog.text
    assert f"GET /api/auth/me status=200 user={user_id}" in caplog.text
    assert DEMO_PASSWORD not in caplog.text
    assert token not in caplog.text


def test_system1_cors_unchanged():
    client = TestClient(create_app(Settings(_env_file=None, agent_mode="system1")))

    res = client.get("/api/health", headers={"Origin": "http://localhost:3000"})

    assert "access-control-allow-credentials" not in res.headers


# ─────────────────────────── 顧客註冊（docs/09 第 2.4 節） ───────────────────────────


def _register(client: TestClient, **overrides):
    body = {"username": "newcustomer", "name": "新顧客", "password": "password123"} | overrides
    return client.post("/api/auth/register", json=body)


def test_register_creates_customer_and_logs_in(client):
    res = _register(client)

    assert res.status_code == 201
    assert res.json()["name"] == "新顧客"
    assert res.json()["role"] == "customer"
    assert f"{COOKIE_NAME}=" in res.headers["set-cookie"]
    # 註冊完直接是登入狀態，之後也能用密碼登入
    assert client.get("/api/auth/me").json()["id"] == res.json()["id"]
    client.post("/api/auth/logout")
    assert _login(client, "newcustomer", "password123").status_code == 200


def test_register_cannot_choose_role_or_send_phone(client):
    # 多的欄位一律拒絕：不能註冊成管理者，也不收電話（憲法第三條第 1、5 款）
    assert _register(client, role="seller").status_code == 422
    assert _register(client, phone="0912345678").status_code == 422


@pytest.mark.parametrize(
    "overrides",
    [
        {"username": "abc"},  # 太短
        {"username": "a" * 31},  # 太長
        {"username": "王小安帳號"},  # 不是英數字
        {"username": "new user"},
        {"name": ""},
        {"name": "   "},
        {"name": "名" * 51},
        {"password": "short7c"},  # 少於 8 字
    ],
)
def test_register_rejects_invalid_input(client, overrides):
    res = _register(client, **overrides)

    assert res.status_code == 422
    assert "set-cookie" not in res.headers


@pytest.mark.parametrize("username", ["customer1", "CUSTOMER1", "Admin"])
def test_register_rejects_taken_username_with_fixed_message(client, username):
    res = _register(client, username=username)

    assert res.status_code == 409
    assert res.json() == {"code": "already_exists", "message": "這個帳號已經有人使用，請換一個"}
    assert "set-cookie" not in res.headers


def test_register_is_rate_limited_per_ip(make_client):
    client = make_client(register_rate_limit_per_minute=2)
    assert _register(client, username="first01").status_code == 201
    client.post("/api/auth/logout")
    assert _register(client, username="second02").status_code == 201
    client.post("/api/auth/logout")

    res = _register(client, username="third003")

    assert res.status_code == 429
    assert res.json()["code"] == "rate_limited"
    assert "Retry-After" in res.headers
