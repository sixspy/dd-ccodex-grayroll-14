"""题面空桩：远程推送 / 实验桥接。

grayroll-14 正确性口径（甲路径，当日封死，禁止甲乙混用）：
- 仅运行中的实验可联接；
- 非运行态联接直接拒写正式回执，正式区零增，不落影子草案；
- 争用闸「实验桥联接互斥」：锁行先落库对他会话可见，败方无正式成功，争用核销单列。
"""
from __future__ import annotations

import json
import time

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from audit_svc import write_audit, write_history
from auth import current_user, require_writer
from db import connect
from locks import acquire, release
from validators import require_flag_key, require_str

router = APIRouter(prefix="/api/stubs", tags=["stubs"])

# 实验态口径：仅 running 放行，其余一律拒写（甲路径，无乙路径影子草案）
EXPERIMENT_STATES = ("running", "stopped", "paused", "completed", "draft")
LINK_POLICY = "甲路径：仅运行中实验可联接，非运行态直接拒写正式回执（正式零增）"
# 模拟桥接实验平台的往返耗时：持锁窗口内锁行已提交、对他会话可见，
# 「实验桥联接互斥」由此可被争用方确定性地观测到（败方 409 + 核销单列）。
BRIDGE_RTT_SECONDS = 0.4


class ExperimentLinkIn(BaseModel):
    flag_key: str
    env_code: str
    experiment_id: str
    experiment_state: str
    note: str = ""


@router.get("/remote-push")
def remote_push_status(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        row = conn.execute("SELECT * FROM remote_push_stub WHERE id=1").fetchone()
    return {"stub": "remote_push", "ready": False, "note": dict(row)["note"] if row else "未初始化"}


@router.post("/remote-push/run")
def remote_push_run(authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    raise HTTPException(501, detail="远程配置推送空桩未接通")


@router.get("/experiment-bridge")
def experiment_status(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        row = conn.execute("SELECT * FROM experiment_bridge_stub WHERE id=1").fetchone()
        links = conn.execute(
            "SELECT COUNT(*) c FROM audit_log WHERE action='experiment_link'"
        ).fetchone()["c"]
    return {
        "stub": "experiment_bridge",
        "ready": True,
        "note": dict(row)["note"] if row else "未初始化",
        "links": links,
        "policy": LINK_POLICY,
    }


@router.post("/experiment-bridge/link")
def experiment_link(body: ExperimentLinkIn, authorization: str | None = Header(default=None)):
    """甲路径：仅运行中实验可联接，正式回执同事务落库；非运行态直接拒写。"""
    user = current_user(authorization)
    require_writer(user)
    flag_key = require_flag_key(body.flag_key)
    env_code = require_str(body.env_code, "环境", 2)
    exp_id = require_str(body.experiment_id, "实验号", 3)
    state = require_str(body.experiment_state, "实验状态", 2).lower()
    if state not in EXPERIMENT_STATES:
        raise HTTPException(400, detail="实验状态非法")
    if state != "running":
        # 甲路径：非运行态联接直接拒写正式回执，正式区零增（在一切写库之前拒绝）
        raise HTTPException(400, detail="仅运行中的实验可联接，非运行态正式零增")
    with connect() as conn:
        conn.isolation_level = None  # 手动事务：锁行须先提交，争用方才可见
        fl = conn.execute("SELECT * FROM flags WHERE key=?", (flag_key,)).fetchone()
        if not fl:
            raise HTTPException(404, detail="开关不存在")
        env = conn.execute("SELECT * FROM environments WHERE code=?", (env_code,)).fetchone()
        if not env:
            raise HTTPException(404, detail="环境不存在")
        key = f"experiment-bridge:{fl['id']}:{env['id']}"
        conn.execute("BEGIN IMMEDIATE")  # 写事务串行化：同时只许一路进入互斥闸
        acquire(conn, key, user["username"])
        conn.commit()  # 锁行落库对他会话可见 → 「实验桥联接互斥」生效，败方核销单列
        try:
            time.sleep(BRIDGE_RTT_SECONDS)  # 桥接往返：持锁窗口，锁行保持可见
            conn.execute("BEGIN IMMEDIATE")  # 业务事务：回执与锁释放同生共死
            now = time.time()
            detail = json.dumps(
                {
                    "flag_id": fl["id"],
                    "env_id": env["id"],
                    "flag_key": flag_key,
                    "env_code": env_code,
                    "experiment_id": exp_id,
                    "experiment_state": state,
                },
                ensure_ascii=False,
            )
            write_history(
                conn, user["username"], "experiment_link",
                f"实验联接 {exp_id}（{state}）", flag_id=fl["id"], env_id=env["id"],
            )
            write_audit(conn, user["username"], "experiment_link", "experiment_bridge", fl["id"], detail)
            release(conn, key, user["username"])
            conn.commit()  # 正式回执与锁释放同事务落库
        except Exception:
            conn.rollback()  # 业务写全部回滚，正式零增
            release(conn, key, user["username"])  # 自动提交单语句释放锁
            raise
    return {
        "mode": "official",
        "linked": True,
        "flag_key": flag_key,
        "env_code": env_code,
        "experiment_id": exp_id,
        "experiment_state": state,
        "path": LINK_POLICY,
    }
