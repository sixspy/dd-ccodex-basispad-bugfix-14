"""变更与业务历史聚合。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from auth import current_user
from db import connect

router = APIRouter(prefix="/api/history", tags=["history"])


@router.get("/timeline")
def timeline(user=Depends(current_user)):
    with connect() as conn:
        events = []
        for r in conn.execute(
            "SELECT id, code, status, created_at, 'ticket' AS kind FROM tickets ORDER BY id DESC LIMIT 30"
        ).fetchall():
            events.append(dict(r))
        for r in conn.execute(
            "SELECT id, code, source AS status, created_at, 'fill' AS kind FROM fills ORDER BY id DESC LIMIT 30"
        ).fetchall():
            events.append(dict(r))
        for r in conn.execute(
            "SELECT fs.id, fs.code, fs.status, fs.created_at, 'funding' AS kind,"
            " (SELECT COUNT(*) FROM funding_ledgers fl"
            "   WHERE fl.snapshot_id=fs.id AND fl.status='settled') AS settled_ledgers"
            " FROM funding_snapshots fs ORDER BY fs.id DESC LIMIT 20"
        ).fetchall():
            e = dict(r)
            # 时间线不得把「作废快照仍挂已结算台账」当成已清。
            e["flag"] = (
                "费率锚点丢失：作废快照仍挂已结算台账"
                if e["status"] == "void" and e["settled_ledgers"]
                else ""
            )
            events.append(e)
        for r in conn.execute(
            "SELECT id, code, status, created_at, 'settle' AS kind FROM settle_batches ORDER BY id DESC LIMIT 20"
        ).fetchall():
            events.append(dict(r))
        for r in conn.execute(
            "SELECT id, code, status, created_at, 'liq' AS kind FROM liquidation_queue ORDER BY id DESC LIMIT 20"
        ).fetchall():
            events.append(dict(r))
        events.sort(key=lambda x: x.get("created_at") or 0, reverse=True)
        return events[:80]
