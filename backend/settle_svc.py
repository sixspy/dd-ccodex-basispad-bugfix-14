"""结算封批。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import current_user, require_roles
from db import audit, connect, row_to_dict
from locks import FUNDING_SETTLE_GUARD, acquire_guard, acquire_lock, release_guard, release_lock
from policies import assert_writable_role, settle_batch_code, unrealized_pnl

router = APIRouter(prefix="/api/settle", tags=["settle"])


class BatchBody(BaseModel):
    title: str
    note: str = ""


@router.get("/batches")
def list_batches(status: str | None = None, user=Depends(current_user)):
    sql = "SELECT * FROM settle_batches"
    args: list = []
    if status:
        sql += " WHERE status=?"
        args.append(status)
    sql += " ORDER BY id DESC"
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


@router.get("/funding-board")
def funding_board(user=Depends(current_user)):
    """结算台账体检：逐快照对账，禁止「快照 void ⇒ 台账已清」的假绿。

    正常形态：快照 void ⇒ 其下无任何仍在账（accrued/settled）的台账；
    台账 settled 而快照仍 accrued 是升正后的正常态，不算冲突。
    仅两种判冲突并点名：
      - 快照 void 却仍挂在账台账（费率锚点已丢，即历史埋雷形态）；
      - 快照 settled 却仍挂 accrued 台账（结算未闭环）。
    """
    with connect() as conn:
        snaps = conn.execute("SELECT * FROM funding_snapshots ORDER BY id").fetchall()
        out = []
        for s in snaps:
            led = conn.execute(
                "SELECT status, COUNT(*) c FROM funding_ledgers WHERE snapshot_id=? GROUP BY status",
                (s["id"],),
            ).fetchall()
            counts = {r["status"]: r["c"] for r in led}
            accrued = counts.get("accrued", 0)
            settled = counts.get("settled", 0)
            voided = counts.get("void", 0)
            on_book = accrued + settled
            issue = ""
            consistent = True
            if s["status"] == "void" and on_book:
                consistent = False
                issue = f"作废快照仍挂 {on_book} 条在账台账（accrued={accrued}, settled={settled}）"
            elif s["status"] == "settled" and accrued:
                consistent = False
                issue = f"已结算快照仍挂 {accrued} 条未结算台账"
            out.append(
                {
                    **dict(s),
                    "ledger_total": accrued + settled + voided,
                    "ledger_accrued": accrued,
                    "ledger_settled": settled,
                    "ledger_void": voided,
                    "consistent": consistent,
                    "issue": issue,
                }
            )
        return out


@router.get("/batches/{bid}")
def get_batch(bid: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute("SELECT * FROM settle_batches WHERE id=?", (bid,)).fetchone()
        if not row:
            raise HTTPException(404, "批次不存在")
        items = [dict(r) for r in conn.execute("SELECT * FROM settle_items WHERE batch_id=?", (bid,)).fetchall()]
        return {**dict(row), "items": items}


@router.post("/batches")
def create_batch(body: BatchBody, user=Depends(require_roles("admin", "trader"))):
    assert_writable_role(user["role"])
    with connect() as conn:
        n = conn.execute("SELECT COUNT(*) c FROM settle_batches").fetchone()["c"] + 1
        code = settle_batch_code(n)
        now = time.time()
        cur = conn.execute(
            "INSERT INTO settle_batches(code,title,status,official,version,funding_count,mtm_total,created_by,created_at,locked_at,note)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (code, body.title, "draft", 0, 1, 0, 0, user["username"], now, None, body.note),
        )
        bid = cur.lastrowid
        # 预览条目
        funding_count = 0
        mtm_total = 0.0
        for p in conn.execute("SELECT * FROM positions").fetchall():
            mark = conn.execute(
                "SELECT mark FROM mark_prices WHERE instrument_id=?", (p["instrument_id"],)
            ).fetchone()
            m = mark["mark"] if mark else p["avg_entry"]
            upnl = unrealized_pnl(p["qty"], p["avg_entry"], m)
            fund = conn.execute(
                "SELECT COALESCE(SUM(payment),0) s FROM funding_ledgers WHERE sleeve_id=? AND instrument_id=? AND status='accrued'",
                (p["sleeve_id"], p["instrument_id"]),
            ).fetchone()["s"]
            if fund:
                funding_count += 1
            mtm_total += upnl
            conn.execute(
                "INSERT INTO settle_items(batch_id,sleeve_id,instrument_id,funding_payment,mtm_pnl,note)"
                " VALUES(?,?,?,?,?,?)",
                (bid, p["sleeve_id"], p["instrument_id"], fund, upnl, ""),
            )
        conn.execute(
            "UPDATE settle_batches SET funding_count=?, mtm_total=? WHERE id=?",
            (funding_count, mtm_total, bid),
        )
        audit(conn, user["username"], "create", "settle_batch", bid, code)
        conn.commit()
        return row_to_dict(conn.execute("SELECT * FROM settle_batches WHERE id=?", (bid,)).fetchone())


@router.post("/batches/{bid}/lock")
def lock_batch(bid: int, user=Depends(require_roles("admin", "trader"))):
    assert_writable_role(user["role"])
    resource = f"settle:{bid}"
    with connect() as conn:
        acquire_lock(conn, resource, user["username"], "lock")
        try:
            row = conn.execute("SELECT * FROM settle_batches WHERE id=?", (bid,)).fetchone()
            if not row:
                raise HTTPException(404, "批次不存在")
            if row["status"] != "draft":
                raise HTTPException(409, "仅 draft 可锁定")
            other = conn.execute(
                "SELECT 1 FROM settle_batches WHERE status='locked' AND id!=?", (bid,)
            ).fetchone()
            if other:
                raise HTTPException(409, "已有其它锁定批次")
            now = time.time()
            conn.execute(
                "UPDATE settle_batches SET status='locked', locked_at=? WHERE id=?",
                (now, bid),
            )
            audit(conn, user["username"], "lock", "settle_batch", bid, row["code"])
            conn.commit()
            return {"ok": True, "status": "locked"}
        finally:
            release_lock(conn, resource, user["username"])
            conn.commit()


@router.post("/batches/{bid}/promote")
def promote_batch(bid: int, user=Depends(require_roles("admin"))):
    """正式升正：同事务写 official；影子升正由题面另实现。

    与费率作废共用「已结算作废互斥」闸：抢败 409、整笔不写。
    """
    assert_writable_role(user["role"])
    resource = f"settle:{bid}"
    with connect() as conn:
        acquire_guard(conn, FUNDING_SETTLE_GUARD, user["token"], "settle_promote")
        acquire_lock(conn, resource, user["username"], "promote")
        try:
            row = conn.execute("SELECT * FROM settle_batches WHERE id=?", (bid,)).fetchone()
            if not row:
                raise HTTPException(404, "批次不存在")
            if row["status"] != "locked":
                raise HTTPException(409, "仅 locked 可升正")
            # 跨表闸：待结算台账所属快照若已被作废，禁止升正（费率锚点已丢）。
            broken = conn.execute(
                "SELECT 1 FROM funding_ledgers l JOIN funding_snapshots s ON s.id=l.snapshot_id"
                " WHERE l.status='accrued' AND s.status='void' LIMIT 1"
            ).fetchone()
            if broken:
                raise HTTPException(409, "存在作废快照仍挂未结算台账，禁止升正")
            # 旧官方降版
            conn.execute(
                "UPDATE settle_batches SET official=0 WHERE official=1"
            )
            conn.execute(
                "UPDATE settle_batches SET status='official', official=1, version=version+1 WHERE id=?",
                (bid,),
            )
            conn.execute(
                "UPDATE funding_ledgers SET status='settled' WHERE status='accrued'"
            )
            audit(conn, user["username"], "promote", "settle_batch", bid, row["code"])
            conn.commit()
            return {"ok": True, "status": "official", "official": 1}
        finally:
            release_lock(conn, resource, user["username"])
            release_guard(conn, FUNDING_SETTLE_GUARD, user["token"])
            conn.commit()


@router.post("/batches/{bid}/void")
def void_batch(bid: int, user=Depends(require_roles("admin"))):
    with connect() as conn:
        row = conn.execute("SELECT * FROM settle_batches WHERE id=?", (bid,)).fetchone()
        if not row:
            raise HTTPException(404, "批次不存在")
        if row["official"] == 1:
            raise HTTPException(409, "官方批次不可直接作废")
        conn.execute("UPDATE settle_batches SET status='void' WHERE id=?", (bid,))
        audit(conn, user["username"], "void", "settle_batch", bid, row["code"])
        conn.commit()
        return {"ok": True}
