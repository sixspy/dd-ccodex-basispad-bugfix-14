"""BUGFIX-14 位甲（见红）：已结算台账对应的费率快照仍可 void 成功。

复现：draft 快照 → 正式计提（ledger=accrued）→ 建批/锁定/升正
（升正把 accrued 台账置 settled，但快照列仍是 accrued）→ 对该快照 void。

当前埋雷：void 只拦 funding_snapshots.status == 'settled' 字面，
未跨表拦 funding_ledgers.status == 'settled'，于是「已结算后正式快照变
void」、结算条目失去费率锚点。期望：整笔拒写（409），快照与 ledger 原样。

修后无需改动本文件即可转绿。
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
    dbmod.DB_PATH = tmp_path_factory.mktemp("bug14_void_red") / "app.db"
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


def _make_settled_snapshot(client, h, code="FND-T14-RED", instrument_id=1):
    now = time.time()
    r = client.post(
        "/api/funding/snapshots",
        headers=h,
        json={
            "code": code,
            "instrument_id": instrument_id,
            "rate": 0.0002,
            "mark_price": 67500,
            "period_start": now - 28800,
            "period_end": now,
            "note": "bugfix-14 red",
        },
    )
    assert r.status_code == 200, r.text
    sid = r.json()["id"]

    r = client.post(f"/api/funding/snapshots/{sid}/accrue", headers=h)
    assert r.status_code == 200, r.text

    r = client.post("/api/settle/batches", headers=h, json={"title": "bugfix14-甲"})
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    r = client.post(f"/api/settle/batches/{bid}/lock", headers=h)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/settle/batches/{bid}/promote", headers=h)
    assert r.status_code == 200, r.text
    return sid, bid


def _snap(client, h, sid):
    rows = client.get("/api/funding/snapshots", headers=h).json()
    return next(s for s in rows if s["id"] == sid)


def _ledgers(client, h, sid):
    return client.get(f"/api/funding/ledgers?snapshot_id={sid}", headers=h).json()


def test_settled_ledger_snapshot_void_is_rejected(client):
    h = _login(client)
    sid, _bid = _make_settled_snapshot(client, h)

    # 前置：快照列仍 accrued（升正只动 ledger），但台账已 settled —— 这就是埋雷点。
    snap = _snap(client, h, sid)
    assert snap["status"] != "void"
    led = _ledgers(client, h, sid)
    assert led and all(x["status"] == "settled" for x in led), led

    # 期望：已结算台账存在时，void 整笔拒写。
    r = client.post(f"/api/funding/snapshots/{sid}/void", headers=h)
    assert r.status_code == 409, (
        f"已结算台账对应的快照仍被 void 成功: {r.status_code} {r.text}"
    )

    # 状态保持：正式快照不变 void，ledger 保持 settled（费率锚点不丢）。
    snap = _snap(client, h, sid)
    assert snap["status"] != "void", "作废企图改写了正式快照"
    led = _ledgers(client, h, sid)
    assert led and all(x["status"] == "settled" for x in led), (
        f"作废企图改写了已结算台账: {[x['status'] for x in led]}"
    )
