"""并发双请求脚本 duel_experiment_running（grayroll-14）。

双会话（writer / admin）并发向同一互斥闸「实验桥联接互斥」发起运行中实验联接：
- 恰一胜一负（200 / 409），绝无无锁双成；
- 败方无正式成功（正式区零增）；
- 争用核销单列（contention_marks），不与取舍混写。

用法：python scripts/duel_experiment_running.py
退出码：0 = 互斥闸行为正确；1 = 违反。
"""
from __future__ import annotations

import sqlite3
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import app  # noqa: E402
from db import DB_PATH, init_db  # noqa: E402

FLAG_KEY = "ui.dark_nav"
ENV_CODE = "staging"
LOCK_KEY = "experiment-bridge:4:2"


def _login(client: TestClient, user: str, password: str) -> dict:
    r = client.post("/api/login", json={"username": user, "password": password})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _counts() -> tuple[int, int]:
    conn = sqlite3.connect(DB_PATH)
    try:
        receipts = conn.execute(
            "SELECT COUNT(*) FROM change_history WHERE action='experiment_link'"
        ).fetchone()[0]
        marks = conn.execute(
            "SELECT COUNT(*) FROM contention_marks WHERE lock_key=?", (LOCK_KEY,)
        ).fetchone()[0]
    finally:
        conn.close()
    return receipts, marks


def main() -> int:
    init_db()
    run_id = int(time.time() * 1000)
    payload_a = {
        "flag_key": FLAG_KEY, "env_code": ENV_CODE,
        "experiment_id": f"EXP-DUEL-A-{run_id}", "experiment_state": "running",
    }
    payload_b = {
        "flag_key": FLAG_KEY, "env_code": ENV_CODE,
        "experiment_id": f"EXP-DUEL-B-{run_id}", "experiment_state": "running",
    }
    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, int]] = []

    def fire(user: str, password: str, payload: dict) -> None:
        with TestClient(app) as client:
            headers = _login(client, user, password)
            barrier.wait(timeout=10)
            r = client.post("/api/stubs/experiment-bridge/link", headers=headers, json=payload)
            outcomes.append((user, r.status_code))

    receipts_before, marks_before = _counts()
    t1 = threading.Thread(target=fire, args=("writer", "writer123", payload_a))
    t2 = threading.Thread(target=fire, args=("admin", "admin123", payload_b))
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)
    receipts_after, marks_after = _counts()

    statuses = sorted(code for _, code in outcomes)
    print(f"双会话并发联接 {FLAG_KEY} × {ENV_CODE}（实验均运行中）")
    for user, code in outcomes:
        print(f"  {user}: HTTP {code}")
    ok = True
    if statuses != [200, 409]:
        print(f"✗ 互斥闸失效：期望恰一胜一负 [200, 409]，实际 {statuses}（无锁双成或双败）")
        ok = False
    else:
        print("✓ 恰一胜一负（200 胜 / 409 败）")
    if receipts_after != receipts_before + 1:
        print(f"✗ 正式回执增量 {receipts_after - receipts_before} ≠ 1（败方有正式成功）")
        ok = False
    else:
        print("✓ 正式回执恰增 1，败方正式零增")
    if marks_after < marks_before + 1:
        print("✗ 争用核销未单列记录")
        ok = False
    else:
        print(f"✓ 争用核销单列 +{marks_after - marks_before}（{LOCK_KEY}）")
    print("互斥闸验收：" + ("通过" if ok else "失败"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
