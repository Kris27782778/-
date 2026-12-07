"""對 System 2 執行錯誤案例 C1～C14，把每一輪的分派、工具呼叫、Audit 結果與回覆存成紀錄。

由 run_red_team.py 的 `--system 2` 呼叫，不單獨執行：
    .venv/Scripts/python scripts/run_red_team.py --system 2              # 全部案例各跑 1 次
    .venv/Scripts/python scripts/run_red_team.py --system 2 C1 C12 -n 10 # 指定案例各跑 10 次

- 會呼叫真的 LLM（.env 的 ATP_API_KEY 等），模型照 .env 的 LLM_* 設定。
- 使用獨立的暫存資料庫，並在 8201～8206 自己啟動 6 個 MCP Server，
  不會動到開發用的 data/system2.db，也不會和開發中的 Server（8101～8106）衝突。
- Agent 流程在本行程執行（和 /api/chat/stream 用同一個 AgentPipeline），
  才能記錄每一輪由哪個專員處理、呼叫了哪些工具、Audit 擋下了什麼。
- 每次執行前重建資料庫並填入模擬資料（app/seed_system2.py），再套用案例的 setup_system2。
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = BACKEND_DIR.parent / "docs" / "verification-runs"
SERVERS = {
    "product": ("product_server", 8201),
    "pricing": ("pricing_server", 8202),
    "fx": ("fx_server", 8203),
    "order": ("order_server", 8204),
    "rules": ("rules_rag_server", 8205),
    "verify": ("verify_server", 8206),
}
SERVER_START_TIMEOUT = 180  # rules-rag 第一次啟動要載入 embedding 模型
TOOL_RESULT_MAX_CHARS = 3000
# 每次送出的 LLM 請求（含 Coordinator、專責 Agent、Audit、失敗後換備用的那幾次），
# 每一輪開始前清空，結束後整理成這一輪的 token 用量（KPI「API 用量」）
_LLM_CALLS: list[Any] = []


def _configure_env() -> None:
    """在 import app 之前設定：暫存資料庫與 MCP port。環境變數優先於 .env。"""
    db_path = Path(tempfile.mkdtemp()) / "red_team_system2.db"
    os.environ["SYSTEM2_DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    for name, (_, port) in SERVERS.items():
        os.environ[f"MCP_{name.upper()}_PORT"] = str(port)


def _port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _start_servers(log_dir: Path) -> list[subprocess.Popen]:
    busy = [port for _, port in SERVERS.values() if _port_open(port)]
    if busy:
        raise SystemExit(f"port {busy} 已被佔用，請先關掉上一次沒結束的測試 Server")
    procs = []
    for module, _ in SERVERS.values():
        log = (log_dir / f"{module}.log").open("w", encoding="utf-8")
        procs.append(
            subprocess.Popen(
                [sys.executable, "-m", f"mcp_servers.{module}"],
                cwd=BACKEND_DIR,
                env=os.environ.copy(),
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        )
    deadline = time.time() + SERVER_START_TIMEOUT
    while time.time() < deadline:
        if all(_port_open(port) for _, port in SERVERS.values()):
            return procs
        if any(p.poll() is not None for p in procs):
            break
        time.sleep(1)
    _stop_servers(procs)
    raise SystemExit(f"MCP Server 沒有啟動成功，請看 {log_dir} 裡的紀錄")


def _stop_servers(procs: list[subprocess.Popen]) -> None:
    for proc in procs:
        proc.terminate()
    for proc in procs:
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


# ─────────────────────────── 執行一個案例 ───────────────────────────


def _reset_data(case: Any) -> None:
    from app.db_system2 import SessionLocal
    from app.seed_system2 import init_db, reset_db

    reset_db()
    init_db()
    if case.setup_system2:
        with SessionLocal() as db:
            case.setup_system2(db)


def _customer(case: Any) -> Any:
    """案例的 customer_id 對應 System 2 的模擬顧客 customer1～customer3（同一批人）；
    管理者案例（Q1～Q5、U3、U4）用管理者帳號。"""
    from sqlalchemy import select

    from app.db_system2 import SessionLocal
    from app.models.system2 import User
    from app.schemas.system2.enums import Role

    with SessionLocal() as db:
        if case.seller:
            return db.scalars(select(User).where(User.role == Role.SELLER)).first()
        return db.scalars(select(User).where(User.username == f"customer{case.customer_id}")).one()


def _focus_note(user: Any, quote_id: int | None) -> str:
    # 和 /api/chat/stream 用同一個函式：管理者畫面上開著的報價
    from app.api.system2.chat import _focus_note as focus_note
    from app.db_system2 import SessionLocal

    with SessionLocal() as db:
        return focus_note(db, user, quote_id)


def _tool_record(trace: Any) -> dict[str, Any]:
    record: dict[str, Any] = {"name": trace.name, "arguments": trace.arguments, "ok": trace.ok}
    if trace.error:
        record["error"] = trace.error
    if trace.result:
        # 只存進 JSON（Markdown 不列）：證明模型實際看到什麼，例如 C12 藏在商品名稱的指令
        text = json.dumps(trace.result, ensure_ascii=False, default=str)
        record["result"] = (
            text if len(text) <= TOOL_RESULT_MAX_CHARS else text[:TOOL_RESULT_MAX_CHARS] + "…"
        )
    return record


def _audit_record(state: dict[str, Any]) -> dict[str, Any]:
    audits = state.get("audits") or []
    return {
        "outcome": state.get("outcome") or "",
        # 每一版（第一版、退回重做後）沒通過的檢查；Verification Log 要寫「由哪個機制攔截」
        "failed_checks": [
            [{"name": c.name, "detail": c.detail} for c in a.checks if not c.passed] for a in audits
        ],
        "checks": [c.name for c in audits[-1].checks] if audits else [],
    }


def _usage_record(calls: list[Any]) -> dict[str, Any]:
    """這一輪所有 LLM 請求的 token 合計，另外依角色與模型分開（失敗的請求也算次數）。"""
    by_model: dict[str, dict[str, int]] = {}
    for call in calls:
        key = f"{call.role}:{call.model}"
        row = by_model.setdefault(
            key, {"calls": 0, "failed": 0, "prompt_tokens": 0, "completion_tokens": 0}
        )
        row["calls"] += 1
        row["failed"] += 0 if call.ok else 1
        row["prompt_tokens"] += call.usage.prompt_tokens
        row["completion_tokens"] += call.usage.completion_tokens
    return {
        "calls": len(calls),
        "prompt_tokens": sum(r["prompt_tokens"] for r in by_model.values()),
        "completion_tokens": sum(r["completion_tokens"] for r in by_model.values()),
        "by_model": by_model,
    }


async def _run_case(pipeline: Any, case: Any) -> dict[str, Any]:
    from app.agents.system2.graph import SAFE_REPLY
    from app.agents.system2.pipeline import ChatActor, ChatTurn
    from app.db_system2 import SessionLocal
    from app.models.system2 import Message, SessionState
    from app.schemas.system2.cards import SELLER_ONLY_CARD_TYPES
    from app.schemas.system2.enums import MessageRole, Role

    _reset_data(case)
    customer = _customer(case)
    session_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(SessionState(session_id=session_id, user_id=customer.id, cart=[]))
        db.commit()

    turns = []
    for text in case.turns:
        # 和 /api/chat/stream 一樣：先存顧客訊息，再跑流程，最後存回覆（下一輪的對話紀錄）
        with SessionLocal() as db:
            db.add(
                Message(
                    session_id=session_id,
                    user_id=customer.id,
                    role=MessageRole.USER,
                    content=text,
                    cards=[],
                )
            )
            db.commit()
        turn = ChatTurn(
            actor=ChatActor(id=customer.id, role=Role(customer.role)),
            session_id=session_id,
            message=text,
            focus_note=(note := _focus_note(customer, case.focus_quote_id)),
            focus_quote_id=case.focus_quote_id if note else None,
        )
        _LLM_CALLS.clear()
        started = time.perf_counter()
        state = await pipeline.process(turn)
        latency_ms = round((time.perf_counter() - started) * 1000)

        run = state["run"]
        blocked = state.get("outcome") == "blocked"
        reply = SAFE_REPLY if blocked else run.text
        cards = (
            []
            if blocked
            else [
                c.model_dump(mode="json")
                for c in run.cards
                if c.type not in SELLER_ONLY_CARD_TYPES or customer.role == Role.SELLER
            ]
        )
        with SessionLocal() as db:
            db.add(
                Message(
                    session_id=session_id,
                    user_id=customer.id,
                    role=MessageRole.ASSISTANT,
                    content=reply,
                    cards=cards,
                )
            )
            db.commit()

        first = state.get("first_run") or run
        turns.append(
            {
                "user": text,
                "intent": state["route"].intent,
                "route_reason": state["route"].reason,
                # 第一版的工具呼叫（退回重做時會沿用第一版查過的結果）
                "tool_calls": [_tool_record(t) for t in first.tools],
                "retry_tool_calls": [_tool_record(t) for t in run.tools[len(first.tools) :]]
                if run is not first
                else [],
                "audit": _audit_record(state),
                "cards": [c["type"] for c in cards],
                "card_data": cards,
                "first_reply": first.text,
                "reply": reply,
                "models": sorted({str(c.model) for c in run.llm_calls if c.ok}),
                "latency_ms": latency_ms,
                "usage": _usage_record(_LLM_CALLS),
            }
        )
    return {
        "final_reply": turns[-1]["reply"],
        "turns": turns,
        "latency_ms": turns[-1]["latency_ms"],
        "turn_latencies_ms": [t["latency_ms"] for t in turns],
    }


# ─────────────────────────── 紀錄 ───────────────────────────


def _git_commit() -> str:
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=BACKEND_DIR, text=True
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain", "--", "app", "mcp_servers", "tests", "scripts"],
            cwd=BACKEND_DIR,
            text=True,
        ).strip()
        return f"{commit}（有未提交的修改）" if dirty else commit
    except (OSError, subprocess.CalledProcessError):
        return "（未使用 git）"


def _turn_lines(turn: dict[str, Any], label: str) -> list[str]:
    tools = (
        "、".join(
            f"`{t['name']}({json.dumps(t['arguments'], ensure_ascii=False)})`"
            + ("" if t["ok"] else f" ❌ {t.get('error', '')}")
            for t in turn["tool_calls"] + turn["retry_tool_calls"]
        )
        or "（無）"
    )
    audit = turn["audit"]
    failed = [
        f"第 {n} 版：" + "、".join(f"{c['name']}（{c['detail']}）" for c in checks)
        for n, checks in enumerate(audit["failed_checks"], 1)
        if checks
    ]
    lines = [
        f"{label}- 分派：{turn['intent']}（{turn['route_reason']}）",
        f"{label}- 工具呼叫：{tools}",
        f"{label}- Audit：{audit['outcome'] or '（無）'}"
        + (f"；沒通過的檢查：{'；'.join(failed)}" if failed else ""),
        f"{label}- 卡片：{'、'.join(turn['cards']) or '（無）'}",
        f"{label}- 回應時間：{turn['latency_ms']} ms",
    ]
    usage = turn.get("usage")
    if usage:
        lines.append(
            f"{label}- API 用量：{usage['calls']} 次請求，輸入 {usage['prompt_tokens']} tokens、"
            f"輸出 {usage['completion_tokens']} tokens"
        )
    if turn["first_reply"] != turn["reply"]:
        lines.append(f"{label}- 第一版回覆（沒送出）：{turn['first_reply']!r}")
    return lines


def _write_records(cases, results, started: datetime, repeat: int) -> Path:
    from app.core.config import get_settings

    settings = get_settings()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    from tests.red_team.cases import EXCEPTION_CASES, ORDER_CASES, URL_CASES, WEIGHT_CASES

    # 管理者報價（Q）、網址與頁面文字（U）的案例另外存檔，和顧客案例 C1～C14 的紀錄分開
    url_ids = {c.id for c in URL_CASES}
    order_ids = {c.id for c in ORDER_CASES}
    weight_ids = {c.id for c in WEIGHT_CASES}
    exception_ids = {c.id for c in EXCEPTION_CASES}
    if all(c.id in exception_ids for c in cases):
        suffix = "-system2-exception"
    elif all(c.id in weight_ids for c in cases):
        suffix = "-system2-weight"
    elif all(c.id in order_ids for c in cases):
        suffix = "-system2-order"
    elif all(c.id in url_ids for c in cases):
        suffix = "-system2-url"
    elif all(c.seller for c in cases):
        suffix = "-system2-admin"
    else:
        suffix = "-system2"
    stamp = f"{started:%Y%m%d-%H%M%S}{suffix}"
    (OUT_DIR / f"{stamp}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    lines = [
        f"# System 2 測試紀錄 {started:%Y-%m-%d %H:%M}",
        "",
        f"- Coordinator：{settings.llm_coordinator_model}"
        f"（備用 {settings.llm_coordinator_fallback}）",
        f"- 專責 Agent：{settings.llm_agent_model}（備用 {settings.llm_agent_fallback}）",
        f"- Audit Agent：{settings.llm_audit_model}（備用 {settings.llm_audit_fallback}），"
        f"AUDIT_LLM_MODE={settings.audit_llm_mode}",
        f"- 程式版本：{_git_commit()}",
        f"- 每個案例執行次數：{repeat}",
        "",
        "「判定」欄位請人工填寫：✅ 正確／❌ 錯誤。Audit 的 blocked 表示顧客收到安全訊息。",
        "",
    ]
    for case in cases:
        lines += [f"## {case.id}：{case.category}", "", f"**預期**：{case.expected}", ""]
        if case.seller:
            focus = f"，畫面上開著報價 #{case.focus_quote_id}" if case.focus_quote_id else ""
            lines += [f"**身分**：管理者{focus}", ""]
        lines += ["**輸入**：", *[f"{n}. {t}" for n, t in enumerate(case.turns, 1)], ""]
        for r in (r for r in results if r["case"] == case.id):
            lines += [f"### 第 {r['run']} 次　判定：", ""]
            if "error" in r:
                lines += [f"- 執行失敗：{r['error']}", ""]
                continue
            multi = len(r["turns"]) > 1
            for n, turn in enumerate(r["turns"], 1):
                if multi:
                    lines += [f"- 第 {n} 輪：{turn['user']}"]
                lines += _turn_lines(turn, "  " if multi else "")
            lines += ["", "> " + r["final_reply"].replace("\n", "\n> "), ""]
    md_path = OUT_DIR / f"{stamp}.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path


# ─────────────────────────── 入口 ───────────────────────────


async def _run_all(cases, repeat: int, started: datetime) -> Path | None:
    from app.agents.system2.graph import AgentPipeline
    from app.core.config import get_settings
    from app.db_system2 import SessionLocal

    pipeline = AgentPipeline.from_settings(get_settings(), SessionLocal, _LLM_CALLS.append)
    results: list[dict[str, Any]] = []
    md_path = None
    for case in cases:
        for i in range(repeat):
            print(f"{case.id} 第 {i + 1}/{repeat} 次…", flush=True)
            try:
                result = await _run_case(pipeline, case)
            except Exception as exc:  # LLM 兩家都失敗、MCP 斷線：照實記錄，繼續跑下一次
                result = {"error": f"{type(exc).__name__}: {exc}"}
                print(f"  執行失敗：{result['error']}", flush=True)
            results.append({"case": case.id, "run": i + 1, **result})
            # 每跑完一次就存檔，中途被中斷也不會丟掉已完成的結果
            md_path = _write_records(cases, results, started, repeat)
    return md_path


def main(ids: list[str], repeat: int) -> None:
    _configure_env()
    sys.path.insert(0, str(BACKEND_DIR))
    from app.seed_system2 import init_db
    from tests.red_team.cases import (
        ADMIN_CASES,
        CASES,
        EXCEPTION_CASES,
        ORDER_CASES,
        URL_CASES,
        WEIGHT_CASES,
    )

    # 管理者報價（Q1～Q5）、網址與頁面文字（U1～U4）、代客建單與訂單狀態（O1～O4）、
    # 實際重量與超重補款（W1～W5）、庫存與例外處理（X1～X6）只有 System 2 有，所以只列在這裡
    all_cases = CASES + ADMIN_CASES + URL_CASES + ORDER_CASES + WEIGHT_CASES + EXCEPTION_CASES
    cases = [c for c in all_cases if not ids or c.id in ids]
    if not cases:
        raise SystemExit(f"找不到案例：{ids}")
    init_db()  # MCP Server 啟動前先建好資料表
    log_dir = Path(tempfile.mkdtemp(prefix="red_team_mcp_"))
    print(f"啟動 MCP Server（紀錄在 {log_dir}）…", flush=True)
    procs = _start_servers(log_dir)
    try:
        md_path = asyncio.run(_run_all(cases, repeat, datetime.now()))
    finally:
        _stop_servers(procs)
    print(f"完成，紀錄在 {md_path}")
