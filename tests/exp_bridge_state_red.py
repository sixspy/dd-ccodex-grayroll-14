"""grayroll-14 失败测甲：停实仍写入正式联接回执。

正确性口径（甲路径，当日封死，禁止甲乙混用）：
- 仅运行中的实验可联接；
- 非运行态联接直接拒写正式回执，正式区（change_history / audit_log）零增；
- 禁止折中双清，禁止只改页角标动画。
"""
import json
import sqlite3
import time

from fastapi.testclient import TestClient

from app import app
from db import DB_PATH, init_db

# 夹具：实验状态为已停止仍发起联接（现状坏行为：ui.dark_nav 联到已停止实验仍写出回执）
STOPPED_LINK = {
    "flag_key": "ui.dark_nav",
    "env_code": "dev",
    "experiment_id": "EXP-STOP-9001",
    "experiment_state": "stopped",
}
# 对照夹具：运行中实验联接（唯一允许落正式回执的形态）
RUNNING_LINK = {
    "flag_key": "ui.dark_nav",
    "env_code": "dev",
    "experiment_id": "EXP-RUN-9002",
    "experiment_state": "running",
}


def _login(client, user="admin", password="admin123"):
    r = client.post("/api/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _formal_receipt_counts():
    """正式回执行数：变更历史 + 审计（正式区，非运行态必须零增）。"""
    conn = sqlite3.connect(DB_PATH)
    try:
        hist = conn.execute(
            "SELECT COUNT(*) FROM change_history WHERE action='experiment_link'"
        ).fetchone()[0]
        audit = conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE action='experiment_link'"
        ).fetchone()[0]
    finally:
        conn.close()
    return hist, audit


def _seed_legacy_stopped_receipt():
    """直接写库，摆入「现状」坏数据：停实实验仍落下的正式回执（dev 环境）。"""
    init_db()
    conn = sqlite3.connect(DB_PATH)
    try:
        now = time.time()
        conn.execute(
            "INSERT INTO change_history(flag_id, env_id, action, detail, actor, created_at) "
            "VALUES(4, 1, 'experiment_link', ?, 'writer', ?)",
            ("实验联接 EXP-STOP-LEGACY-1（stopped）", now),
        )
        conn.execute(
            "INSERT INTO audit_log(actor, action, entity, entity_id, detail, created_at) "
            "VALUES('writer', 'experiment_link', 'experiment_bridge', 4, ?, ?)",
            (
                json.dumps(
                    {
                        "flag_id": 4,
                        "env_id": 1,
                        "flag_key": "ui.dark_nav",
                        "env_code": "dev",
                        "experiment_id": "EXP-STOP-LEGACY-1",
                        "experiment_state": "stopped",
                    },
                    ensure_ascii=False,
                ),
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_stopped_experiment_link_refused_zero_formal_growth():
    """测甲：停实发起联接 → 直接拒写，正式零增，求值/开关联查不带停实实验。"""
    _seed_legacy_stopped_receipt()  # 现状遗留：停实回执坏数据，联查必须挡下
    with TestClient(app) as client:
        h = _login(client)
        before = _formal_receipt_counts()
        r = client.post("/api/stubs/experiment-bridge/link", headers=h, json=STOPPED_LINK)
        assert r.status_code == 400, r.text  # 停实拒写
        assert "仅运行中" in r.json()["detail"]
        assert _formal_receipt_counts() == before  # 非运行态正式零增
        # 求值服务联查：不得带出停实实验块
        ev = client.post(
            "/api/evaluate",
            headers=h,
            json={"flag_key": "ui.dark_nav", "env_code": "dev", "subject_key": "u-1001"},
        )
        assert ev.status_code == 200, ev.text
        assert ev.json().get("experiment") is None
        # 开关服务联查：dev 环境不得出现任何实验联接
        flags = client.get("/api/flags", headers=h).json()["items"]
        dark = next(f for f in flags if f["key"] == "ui.dark_nav")
        linked_dev = [x for x in (dark.get("experiments") or []) if x["env_id"] == 1]
        assert linked_dev == []


def test_running_experiment_link_writes_official_receipt():
    """假绿钉（历史/求值/开关分属不同服务）：拒一切或只改页角标的假实现过不了。"""
    with TestClient(app) as client:
        h = _login(client)
        before = _formal_receipt_counts()
        r = client.post("/api/stubs/experiment-bridge/link", headers=h, json=RUNNING_LINK)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["mode"] == "official"
        assert body["linked"] is True
        assert body["experiment_id"] == "EXP-RUN-9002"
        after = _formal_receipt_counts()
        assert after == (before[0] + 1, before[1] + 1)  # 正式回执同事务落库
        # 历史服务：正式回执入变更历史
        items = client.get("/api/history", headers=h).json()["items"]
        assert any(
            i["action"] == "experiment_link" and "EXP-RUN-9002" in i["detail"] for i in items
        )
        # 求值服务：运行中实验联接参与联查
        ev = client.post(
            "/api/evaluate",
            headers=h,
            json={"flag_key": "ui.dark_nav", "env_code": "dev", "subject_key": "u-1001"},
        ).json()
        assert ev["experiment"]["id"] == "EXP-RUN-9002"
        assert ev["experiment"]["state"] == "running"
        # 开关服务：开关联查可见运行中实验
        flags = client.get("/api/flags", headers=h).json()["items"]
        dark = next(f for f in flags if f["key"] == "ui.dark_nav")
        assert {"env_id": 1, "experiment_id": "EXP-RUN-9002"} in dark["experiments"]
