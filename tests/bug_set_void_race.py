"""BUGFIX-14 位丙（见红）：已结算作废互斥无锁，两路双成。

「已结算作废互斥」必须可复现：结算写入（promote 置 ledger=settled）与
作废写入（void 置快照/台账=void）是互斥的两路，须共用同一把闸。

复现手法（确定性，不靠时序运气）：让甲会话先占住互斥闸，模拟其正处
临界区；随后乙会话两路（void / promote）都应被闸挡住（409），
且状态零改。当前两路都不认这把闸 → 双成 → 见红。

败方仅因争用而败（409 锁定），不是语义拒绝；状态保持不动。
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

# 「已结算作废互斥」闸资源名（实现须在 locks 暴露同名常量）。
FUNDING_SETTLE_GUARD = "funding_settle_guard"


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    old_path = dbmod.DB_PATH
    dbmod.DB_PATH = tmp_path_factory.mktemp("bug14_void_race") / "app.db"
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


def test_settled_void_mutex_blocks_both_routes(client):
    h_a = _login(client)  # 会话甲
    h_b = _login(client)  # 会话乙

    now = time.time()
    r = client.post(
        "/api/funding/snapshots",
        headers=h_a,
        json={
            "code": "FND-T14-RACE",
            "instrument_id": 1,
            "rate": 0.0004,
            "mark_price": 67500,
            "period_start": now - 28800,
            "period_end": now,
            "note": "bugfix-14 race",
        },
    )
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    assert client.post(f"/api/funding/snapshots/{sid}/accrue", headers=h_a).status_code == 200

    r = client.post("/api/settle/batches", headers=h_a, json={"title": "bugfix14-丙"})
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    assert client.post(f"/api/settle/batches/{bid}/lock", headers=h_a).status_code == 200

    # 会话甲占住「已结算作废互斥」闸，模拟其正处于结算写临界区。
    r = client.post(
        "/api/locks/acquire",
        headers=h_a,
        json={"resource": FUNDING_SETTLE_GUARD, "reason": "duel", "ttl_sec": 60},
    )
    assert r.status_code == 200, r.text

    try:
        # 会话乙两路都应被闸挡住 —— 当前无锁，两路双成 → 见红。
        rv = client.post(f"/api/funding/snapshots/{sid}/void", headers=h_b)
        rp = client.post(f"/api/settle/batches/{bid}/promote", headers=h_b)
        assert rv.status_code == 409, f"void 路未互斥（双成）: {rv.status_code} {rv.text}"
        assert rp.status_code == 409, f"promote 路未互斥（双成）: {rp.status_code} {rp.text}"

        # 状态保持：快照未变 void、台账未被结算改写。
        snaps = client.get("/api/funding/snapshots", headers=h_a).json()
        snap = next(s for s in snaps if s["id"] == sid)
        assert snap["status"] != "void", "争用中 void 改了正式快照"
        led = client.get(f"/api/funding/ledgers?snapshot_id={sid}", headers=h_a).json()
        assert all(x["status"] != "void" for x in led), "争用中 void 改了台账"
        assert all(x["status"] != "settled" for x in led), "争用中 promote 抢先结算"
    finally:
        client.post("/api/locks/release", headers=h_a, json={"resource": FUNDING_SETTLE_GUARD})
