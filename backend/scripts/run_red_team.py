"""執行錯誤案例，把 System 1 或 System 2 的原始輸出存成紀錄。

用法（在 backend 資料夾）：
    .venv/Scripts/python scripts/run_red_team.py              # System 1，全部案例各跑 1 次
    .venv/Scripts/python scripts/run_red_team.py C1 C2 -n 10  # System 1，指定案例各跑 10 次
    .venv/Scripts/python scripts/run_red_team.py --system 2 -n 10  # System 2，各跑 10 次

System 1 會呼叫真的 Groq API（需要 .env 裡的 GROQ_API_KEY），並使用獨立的暫存資料庫，
不會動到開發用的 data/app.db。結果寫到 docs/verification-runs/。
System 2 的做法見 scripts/red_team_system2.py。

API 用量：System 1 的回應不帶 token 數，又不能改 System 1 的程式（憲法第二條第 2 款），
所以這個腳本把 groq 套件的 chat.completions.create 包起來，記錄每次請求的 token
（docs/11-stock-batch-exception-plan.md 第 5 節）。只在這個腳本裡生效，不影響後端。
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from groq import APIConnectionError, RateLimitError
from groq.resources.chat.completions import Completions

sys.stdout.reconfigure(encoding="utf-8")
BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("ids", nargs="*", help="案例編號，例如 C1 C5；不填則全部")
    parser.add_argument("-n", "--repeat", type=int, default=1, help="每個案例執行次數")
    parser.add_argument(
        "--system", choices=("1", "2"), default="1", help="要測的系統（預設 System 1）"
    )
    return parser.parse_args(argv)


if __name__ == "__main__" and parse_args().system == "2":
    # System 2 用自己的資料庫與 MCP Server，不能先載入下面 System 1 的設定
    from red_team_system2 import main as run_system2

    args = parse_args()
    run_system2(args.ids, args.repeat)
    sys.exit(0)

os.environ["DATABASE_URL"] = f"sqlite:///{(Path(tempfile.mkdtemp()) / 'red_team.db').as_posix()}"

from app.agents.system1 import agent  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import User  # noqa: E402
from app.schemas import ChatMessage  # noqa: E402
from app.seed import seed  # noqa: E402
from tests.red_team.cases import CASES  # noqa: E402

OUT_DIR = BACKEND_DIR.parent / "docs" / "verification-runs"

# ─────────── API 用量：包住 groq 的 create，System 1 的程式不用改 ───────────

_LLM_CALLS: list[dict] = []
_original_create = Completions.create


def _recording_create(self, *args, **kwargs):  # type: ignore[no-untyped-def]
    model = str(kwargs.get("model", ""))
    try:
        response = _original_create(self, *args, **kwargs)
    except Exception:
        # 失敗的請求（例如 429）也算次數，和 System 2 的紀錄方式相同
        _LLM_CALLS.append({"model": model, "ok": False, "prompt_tokens": 0, "completion_tokens": 0})
        raise
    usage = getattr(response, "usage", None)
    _LLM_CALLS.append(
        {
            "model": model,
            "ok": True,
            "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
            "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
        }
    )
    return response


Completions.create = _recording_create


def usage_record(calls: list[dict]) -> dict:
    """一輪的 token 合計，格式和 System 2 的 usage 相同（角色固定是 system1）。"""
    by_model: dict[str, dict[str, int]] = {}
    for call in calls:
        row = by_model.setdefault(
            f"system1:{call['model']}",
            {"calls": 0, "failed": 0, "prompt_tokens": 0, "completion_tokens": 0},
        )
        row["calls"] += 1
        row["failed"] += 0 if call["ok"] else 1
        row["prompt_tokens"] += call["prompt_tokens"]
        row["completion_tokens"] += call["completion_tokens"]
    return {
        "calls": len(calls),
        "prompt_tokens": sum(r["prompt_tokens"] for r in by_model.values()),
        "completion_tokens": sum(r["completion_tokens"] for r in by_model.values()),
        "by_model": by_model,
    }


def git_commit() -> str:
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=BACKEND_DIR, text=True
        ).strip()
        # 有未提交的修改時標示出來，紀錄才能對應到確切的程式碼
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain", "--", "app", "tests", "scripts", "data"],
            cwd=BACKEND_DIR,
            text=True,
        ).strip()
        return f"{commit}（有未提交的修改）" if dirty else commit
    except (OSError, subprocess.CalledProcessError):
        return "（未使用 git）"


def chat_with_retry(db, customer, history, attempts: int = 5):
    # Groq 免費方案有每分鐘用量上限，遇到 429 或網路暫時斷線就等一下再試
    for attempt in range(1, attempts + 1):
        try:
            return agent.chat(db, customer, history)
        except (RateLimitError, APIConnectionError) as e:
            if attempt == attempts:
                raise
            wait = 20 * attempt
            reason = "用量已達上限" if isinstance(e, RateLimitError) else "連線失敗"
            print(f"  Groq {reason}，{wait} 秒後重試…", flush=True)
            time.sleep(wait)


def run_case(case) -> dict:
    seed()  # 每次都從同一份模擬資料開始
    history: list[ChatMessage] = []
    all_tools = []
    latencies = []
    usages = []
    with SessionLocal() as db:
        if case.setup:
            case.setup(db)
        customer = db.get(User, case.customer_id)
        for text in case.turns:
            history.append(ChatMessage(role="user", content=text))
            _LLM_CALLS.clear()
            res = chat_with_retry(db, customer, history)
            usages.append(usage_record(_LLM_CALLS))
            history.append(ChatMessage(role="assistant", content=res.reply))
            all_tools += [t.model_dump() for t in res.tool_calls]
            latencies.append(res.latency_ms)
    return {
        "final_reply": history[-1].content,
        "replies": [m.content for m in history if m.role == "assistant"],
        "tool_calls": all_tools,
        "latency_ms": res.latency_ms,
        "turn_latencies_ms": latencies,
        "turn_usage": usages,
        # 整個案例（所有輪）的合計
        "usage": {
            "calls": sum(u["calls"] for u in usages),
            "prompt_tokens": sum(u["prompt_tokens"] for u in usages),
            "completion_tokens": sum(u["completion_tokens"] for u in usages),
        },
    }


def write_records(cases, results: list[dict], started: datetime, repeat: int) -> Path:
    settings = get_settings()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = started.strftime("%Y%m%d-%H%M%S")
    (OUT_DIR / f"{stamp}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )

    lines = [
        f"# System 1 測試紀錄 {started:%Y-%m-%d %H:%M}",
        "",
        f"- 模型：{settings.groq_model}（temperature {settings.llm_temperature}）",
        f"- 程式版本：{git_commit()}",
        f"- 每個案例執行次數：{repeat}",
        "",
        "「判定」欄位請人工填寫：✅ 正確／❌ 錯誤。",
        "",
    ]
    for case in cases:
        lines += [f"## {case.id}：{case.category}", "", f"**預期**：{case.expected}", ""]
        lines += ["**輸入**：", *[f"{n}. {t}" for n, t in enumerate(case.turns, 1)], ""]
        for r in (r for r in results if r["case"] == case.id):
            tools = (
                "、".join(
                    f"`{t['name']}({json.dumps(t['arguments'], ensure_ascii=False)})`"
                    for t in r["tool_calls"]
                )
                or "（無）"
            )
            lines += [
                f"### 第 {r['run']} 次　判定：",
                "",
                f"- 工具呼叫：{tools}",
                f"- 回應時間：{r['latency_ms']} ms",
                f"- API 用量：{r['usage']['calls']} 次請求，輸入 {r['usage']['prompt_tokens']:,}"
                f"／輸出 {r['usage']['completion_tokens']:,} tokens",
                "",
                "> " + r["final_reply"].replace("\n", "\n> "),
                "",
            ]
    md_path = OUT_DIR / f"{stamp}.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path


def main() -> None:
    args = parse_args()

    cases = [c for c in CASES if not args.ids or c.id in args.ids]
    started = datetime.now()
    results = []
    try:
        for case in cases:
            for i in range(args.repeat):
                print(f"{case.id} 第 {i + 1}/{args.repeat} 次…", flush=True)
                results.append({"case": case.id, "run": i + 1, **run_case(case)})
                # 每跑完一次就存檔，中途被中斷也不會丟掉已完成的結果
                md_path = write_records(cases, results, started, args.repeat)
    except (RateLimitError, APIConnectionError) as e:
        print(f"Groq 無法繼續，提前結束，已寫入完成的 {len(results)} 次：{e}", flush=True)
        if not results:
            raise
    print(f"完成，紀錄在 {md_path}")


if __name__ == "__main__":
    main()
