"""驗證日誌 API：只有管理者看得到，新的在前，可以只看沒通過的。"""

from app.models.system2 import AuditLog


def _log(api, *, passed: bool, check: str, action: str, detail: dict | None = None) -> AuditLog:
    log = AuditLog(
        session_id="6f1c2a4e-0000-4000-8000-000000000001",
        user_id=api.an.id,
        agent="quote_agent",
        check_type=check,
        passed=passed,
        original_output="背心預估 NT$123。",
        corrected_output=None if passed else "背心的預估價格請看下方卡片。",
        action_taken=action,
        detail=detail or {},
        model="atp:gpt-5.6-luna",
    )
    api.db.add(log)
    api.db.commit()
    return log


def test_requires_login_and_seller(api):
    assert api.client().get("/api/audit-logs").status_code == 401
    assert api.client("customer1").get("/api/audit-logs").status_code == 403


def test_lists_newest_first_with_reason_for_failures(api):
    ok = _log(
        api, passed=True, check="amounts_grounded", action="passed", detail={"detail": "金額有出處"}
    )
    bad = _log(
        api,
        passed=False,
        check="amounts_grounded",
        action="retried",
        detail={"detail": "NT$123 不是工具算的", "version": 1},
    )

    body = api.client("admin").get("/api/audit-logs").json()
    assert [r["id"] for r in body] == [bad.id, ok.id]
    first = body[0]
    assert first["passed"] is False and first["action_taken"] == "retried"
    assert first["reason"] == "NT$123 不是工具算的"
    assert first["corrected_output"] == "背心的預估價格請看下方卡片。"
    assert first["model"] == "atp:gpt-5.6-luna"
    # 通過的檢查不顯示原因
    assert body[1]["reason"] is None
    # 不回傳使用者 id 與內部 detail
    assert "user_id" not in first and "detail" not in first


def test_blocked_filter_and_limit(api):
    for _ in range(3):
        _log(api, passed=True, check="estimate_not_final", action="passed")
    bad = _log(api, passed=False, check="no_state_change_claim", action="escalated")

    client = api.client("admin")
    blocked = client.get("/api/audit-logs?blocked=true").json()
    assert [r["id"] for r in blocked] == [bad.id]
    assert len(client.get("/api/audit-logs?limit=2").json()) == 2
    assert client.get("/api/audit-logs?limit=0").status_code == 422
