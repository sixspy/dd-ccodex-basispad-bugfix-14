"""写路径资源锁。"""
from __future__ import annotations

import sqlite3
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import current_user
from db import connect

router = APIRouter(prefix="/api/locks", tags=["locks"])

# 「已结算作废互斥」闸：结算升正（settle promote）与费率作废（funding void）
# 共用同一把资源锁，避免 settled 快照在临界区内被 void、或 void 与结算双成。
FUNDING_SETTLE_GUARD = "funding_settle_guard"


class LockBody(BaseModel):
    resource: str
    reason: str = ""
    ttl_sec: int = 120


def acquire_lock(conn, resource: str, holder: str, reason: str = "", ttl_sec: int = 120) -> None:
    now = time.time()
    conn.execute("DELETE FROM write_locks WHERE expires_at < ?", (now,))
    row = conn.execute("SELECT * FROM write_locks WHERE resource=?", (resource,)).fetchone()
    if row and row["holder"] != holder and row["expires_at"] > now:
        raise HTTPException(409, f"资源锁定中: {resource} by {row['holder']}")
    conn.execute("DELETE FROM write_locks WHERE resource=?", (resource,))
    conn.execute(
        "INSERT INTO write_locks(resource,holder,reason,expires_at) VALUES(?,?,?,?)",
        (resource, holder, reason, now + ttl_sec),
    )


def release_lock(conn, resource: str, holder: str) -> None:
    conn.execute("DELETE FROM write_locks WHERE resource=? AND holder=?", (resource, holder))


def acquire_guard(conn, resource: str, holder: str, reason: str = "", ttl_sec: int = 120) -> None:
    """互斥闸：单条 UPSERT 原子抢占，杜绝读-再-写双成。

    holder 须是会话唯一标识（同会话可重入刷新），不同会话抢同一闸必有一败。
    抢败即 409，且不写任何业务行。
    """
    now = time.time()
    conn.execute("DELETE FROM write_locks WHERE expires_at < ?", (now,))
    cur = conn.execute(
        "INSERT INTO write_locks(resource,holder,reason,expires_at) VALUES(?,?,?,?)"
        " ON CONFLICT(resource) DO UPDATE SET holder=excluded.holder, reason=excluded.reason,"
        " expires_at=excluded.expires_at"
        " WHERE write_locks.expires_at <= ? OR write_locks.holder = ?",
        (resource, holder, reason, now + ttl_sec, now, holder),
    )
    if cur.rowcount != 1:
        row = conn.execute("SELECT holder FROM write_locks WHERE resource=?", (resource,)).fetchone()
        who = row["holder"] if row else "?"
        raise HTTPException(409, f"资源锁定中: {resource} by {who}")
    conn.commit()


def release_guard(conn, resource: str, holder: str) -> None:
    conn.execute("DELETE FROM write_locks WHERE resource=? AND holder=?", (resource, holder))
    conn.commit()


@router.get("")
def list_locks(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute("SELECT * FROM write_locks ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]


@router.post("/acquire")
def api_acquire(body: LockBody, user=Depends(current_user)):
    with connect() as conn:
        acquire_lock(conn, body.resource, user["username"], body.reason, body.ttl_sec)
        conn.commit()
    return {"ok": True, "resource": body.resource, "holder": user["username"]}


@router.post("/release")
def api_release(body: LockBody, user=Depends(current_user)):
    with connect() as conn:
        release_lock(conn, body.resource, user["username"])
        conn.commit()
    return {"ok": True}
