"""BUGFIX-14 位乙（见红）：结算页把作废快照当成台账已清（假绿）。

场景：库里已存在历史坏数据 —— 快照 status='void'，但其下仍挂着
status='settled' 的费率台账（正是位甲埋雷过往留下的形态）。
结算封批页的台账总览必须点名这种「作废快照仍挂已结算台账」冲突，
而不能按「快照 void ⇒ 已清」刷成绿色。

当前没有该跨表体检口，页面无从举报 → 计为假绿。修后
GET /api/settle/funding-board 返回 consistent=false 并点名冲突。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402

from app import app  # noqa: E402


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    old_path = dbmod.DB_PATH
    dbmod.DB_PATH = tmp_path_factory.mktemp("bug14_board_fake") / "app.db"
    dbmod.init_db()
    try:
        with TestClient(app) as c:
            yield c
    finally:
        dbmod.DB_PATH = old_path


def _login(client, username="admin", password="admin123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _plant_void_with_settled_ledger(code="FND-T14-FAKE"):
    """绕过接口直接落历史坏数据：void 快照 + 仍挂 settled 台账。"""
    now = time.time()
    with dbmod.connect() as conn:
        cur = conn.execute(
            "INSERT INTO funding_snapshots(code,instrument_id,rate,mark_price,status,"
            "period_start,period_end,created_at,note) VALUES(?,?,?,?,?,?,?,?,?)",
            (code, 1, 0.0003, 67000, "void", now - 100, now, now, "planted-fake-green"),
        )
        sid = cur.lastrowid
        conn.execute(
            "INSERT INTO funding_ledgers(code,snapshot_id,sleeve_id,instrument_id,"
            "position_qty,payment,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
            ("FLG-T14-FAKE", sid, 1, 1, 0.5, -3.0, "settled", now),
        )
        conn.commit()
    return sid


def test_settle_board_flags_void_but_settled(client):
    h = _login(client)
    sid = _plant_void_with_settled_ledger()

    r = client.get("/api/settle/funding-board", headers=h)
    assert r.status_code == 200, f"缺少结算台账体检口: {r.status_code} {r.text}"
    rows = r.json()
    row = next((x for x in rows if x["id"] == sid), None)
    assert row is not None, "体检口未覆盖该快照"
    assert row["consistent"] is False, f"作废快照仍挂已结算台账却未点名: {row}"
    assert row["ledger_settled"] >= 1, row
    assert "作废" in (row.get("issue") or ""), f"冲突未点名作废: {row}"
