"""grayroll-14 失败测乙：规则备注把未升正停实联接当成已绑定。

实验态与规则备注联接要联查：
- 规则备注只认「运行中实验」的正式联接回执；
- 停实联接（API 拒写后的零增，以及现状遗留的停实回执坏数据）一律不得当成已绑定。
"""
import json
import sqlite3
import time

from fastapi.testclient import TestClient

from app import app
from db import DB_PATH, init_db

# 夹具：实验状态为已停止仍发起联接（prod 环境，ui.dark_nav 在 prod 有正式规则）
STOPPED_LINK = {
    "flag_key": "ui.dark_nav",
    "env_code": "prod",
    "experiment_id": "EXP-STOP-9003",
    "experiment_state": "stopped",
}
RUNNING_LINK = {
    "flag_key": "ui.dark_nav",
    "env_code": "prod",
    "experiment_id": "EXP-RUN-9004",
    "experiment_state": "running",
}
LEGACY_STOPPED_EXP = "EXP-STOP-LEGACY-4"  # 现状遗留：停实仍写出的正式回执坏数据


def _login(client, user="admin", password="admin123"):
    r = client.post("/api/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _prod_rule(rules):
    official = rules.json()["official"]
    return next(r for r in official if r["flag_id"] == 4 and r["env_id"] == 3)


def _seed_legacy_stopped_receipt():
    """直接写库，摆入「现状」坏数据：停实实验仍落下的正式联接回执。"""
    init_db()
    conn = sqlite3.connect(DB_PATH)
    try:
        now = time.time()
        conn.execute(
            "INSERT INTO change_history(flag_id, env_id, action, detail, actor, created_at) "
            "VALUES(4, 3, 'experiment_link', ?, 'writer', ?)",
            (f"实验联接 {LEGACY_STOPPED_EXP}（stopped）", now),
        )
        conn.execute(
            "INSERT INTO audit_log(actor, action, entity, entity_id, detail, created_at) "
            "VALUES('writer', 'experiment_link', 'experiment_bridge', 4, ?, ?)",
            (
                json.dumps(
                    {
                        "flag_id": 4,
                        "env_id": 3,
                        "flag_key": "ui.dark_nav",
                        "env_code": "prod",
                        "experiment_id": LEGACY_STOPPED_EXP,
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


def test_rule_note_ignores_unpromoted_stopped_link():
    """测乙：停实联接（拒写 + 遗留回执）不得被规则备注当成已绑定。"""
    _seed_legacy_stopped_receipt()
    with TestClient(app) as client:
        h = _login(client)
        r = client.post("/api/stubs/experiment-bridge/link", headers=h, json=STOPPED_LINK)
        assert r.status_code == 400, r.text  # 停实拒写，正式零增
        note = _prod_rule(client.get("/api/rules", headers=h)).get("experiment")
        assert note is None, f"停实号不得出现在规则备注：{note}"


def test_rule_note_binds_running_link_only():
    """假绿钉（规则服务）：备注永远置空的假实现过不了；联查只认运行中。"""
    with TestClient(app) as client:
        h = _login(client)
        r = client.post("/api/stubs/experiment-bridge/link", headers=h, json=RUNNING_LINK)
        assert r.status_code == 200, r.text
        note = _prod_rule(client.get("/api/rules", headers=h))["experiment"]
        assert note["id"] == "EXP-RUN-9004"
        assert note["state"] == "running"
