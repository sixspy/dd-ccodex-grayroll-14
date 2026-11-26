"""grayroll-14 争用失败测：两路「实验桥联接互斥」无锁双成。

争用闸「实验桥联接互斥」：
- 同一开关+环境同时只许一路正式联接，败方无正式成功（正式区零增）；
- 争用核销单列（contention_marks / 历史接口 contention 单列），不与取舍混写。
"""
import sqlite3
import threading
import time

from fastapi.testclient import TestClient

from app import app
from db import DB_PATH, init_db

# 夹具：两路运行中实验联接同时打向同一互斥闸（ui.dark_nav × staging）
LOCK_KEY = "experiment-bridge:4:2"
DUEL_A = {
    "flag_key": "ui.dark_nav",
    "env_code": "staging",
    "experiment_id": "EXP-DUEL-A",
    "experiment_state": "running",
}
DUEL_B = {
    "flag_key": "ui.dark_nav",
    "env_code": "staging",
    "experiment_id": "EXP-DUEL-B",
    "experiment_state": "running",
}
RACE_LINK = {
    "flag_key": "ui.dark_nav",
    "env_code": "staging",
    "experiment_id": "EXP-RACE-9005",
    "experiment_state": "running",
}


def _login(client, user, password):
    r = client.post("/api/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _formal_receipt_count():
    conn = sqlite3.connect(DB_PATH)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM change_history WHERE action='experiment_link'"
        ).fetchone()[0]
    finally:
        conn.close()


def _contention_count():
    conn = sqlite3.connect(DB_PATH)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM contention_marks WHERE lock_key=?", (LOCK_KEY,)
        ).fetchone()[0]
    finally:
        conn.close()


def _hold_lock(holder="writer", ttl=30.0):
    """直接写库预持互斥闸：模拟另一会话已占有「实验桥联接互斥」。"""
    init_db()
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            "INSERT INTO row_locks(lock_key, holder, expires_at) VALUES(?,?,?) "
            "ON CONFLICT(lock_key) DO UPDATE SET holder=excluded.holder, expires_at=excluded.expires_at",
            (LOCK_KEY, holder, time.time() + ttl),
        )
        conn.commit()
    finally:
        conn.close()


def _drop_lock():
    init_db()
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute("DELETE FROM row_locks WHERE lock_key=?", (LOCK_KEY,))
        conn.commit()
    finally:
        conn.close()


def test_contention_loser_zero_formal_success():
    """争用：锁被占有时败方 409、正式零增、核销单列；放锁后胜方才许落正式回执。"""
    _drop_lock()
    # 每次运行独立实验号，避免历史库中上一轮胜方回执干扰「败方零写」判定
    payload = dict(RACE_LINK, experiment_id=f"EXP-RACE-{int(time.time() * 1000)}")
    with TestClient(app) as client:
        h = _login(client, "admin", "admin123")
        _hold_lock(holder="writer")
        receipts_before = _formal_receipt_count()
        marks_before = _contention_count()
        r = client.post("/api/stubs/experiment-bridge/link", headers=h, json=payload)
        assert r.status_code == 409, r.text  # 败方无正式成功
        assert _formal_receipt_count() == receipts_before  # 败方正式零增
        assert _contention_count() == marks_before + 1  # 争用核销单列
        # 历史服务：核销单列在 contention，取舍（items）不混写败方
        hist = client.get("/api/history", headers=h).json()
        assert any(m["lock_key"] == LOCK_KEY for m in hist["contention"])
        assert not any(
            i["action"] == "experiment_link" and payload["experiment_id"] in i["detail"]
            for i in hist["items"]
        )
        _drop_lock()
        r2 = client.post("/api/stubs/experiment-bridge/link", headers=h, json=payload)
        assert r2.status_code == 200, r2.text
        assert _formal_receipt_count() == receipts_before + 1


def test_concurrent_duel_single_winner():
    """争用：双会话并发双请求同一互斥闸，恰一胜一负，绝无无锁双成。"""
    _drop_lock()
    barrier = threading.Barrier(2)
    outcomes = []

    def _fire(user, password, payload):
        with TestClient(app) as c:
            h = _login(c, user, password)
            barrier.wait(timeout=10)
            r = c.post("/api/stubs/experiment-bridge/link", headers=h, json=payload)
            outcomes.append(r.status_code)

    receipts_before = _formal_receipt_count()
    marks_before = _contention_count()
    t1 = threading.Thread(target=_fire, args=("writer", "writer123", DUEL_A))
    t2 = threading.Thread(target=_fire, args=("admin", "admin123", DUEL_B))
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)
    assert sorted(outcomes) == [200, 409], f"无锁双成或双败：{outcomes}"
    assert _formal_receipt_count() == receipts_before + 1  # 恰一路正式成功
    assert _contention_count() >= marks_before + 1  # 败方核销单列
