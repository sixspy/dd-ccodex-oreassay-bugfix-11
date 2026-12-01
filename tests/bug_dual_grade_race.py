"""指纹丙「dual formal no reject」：双会话争用「双证修链锁」。

同一矿样双正式证写路径以「双证修链锁」串行化。双会话对打点名
duel_bug_dual_grade：赢方持有锁可写正式，输方不得写正式占；
输方争用失败须留痕于锁册 lock_events。
本测先见红：无锁守卫时输方照样落一张 official。
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

DB_FILE = ROOT / "data" / "bug_dual_grade_race.db"
DUEL_LOCK = "双证修链锁"


from app import app  # noqa: E402


@pytest.fixture(scope="module")
def clients():
    prev = dbmod.DB_PATH
    dbmod.DB_PATH = DB_FILE
    if DB_FILE.exists():
        DB_FILE.unlink()
    dbmod.init_db()
    with TestClient(app) as a, TestClient(app) as b:
        yield a, b
    dbmod.DB_PATH = prev
    for suffix in ("", "-wal", "-shm", "-journal"):
        p = DB_FILE.with_name(DB_FILE.name + suffix)
        if p.exists():
            p.unlink()


def _login(client, username, password):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _sealed_sample_with_assay(client, headers, prefix):
    stamp = time.time_ns()
    lot = client.post(
        "/api/lots",
        headers=headers,
        json={
            "code": f"LOT-{prefix}-{stamp}",
            "mine_id": 1,
            "ore_kind": "铜精矿",
            "gross_tonnes": 1000,
        },
    ).json()
    sample = client.post(
        "/api/samples",
        headers=headers,
        json={"code": f"SMP-{prefix}-{stamp}", "lot_id": lot["id"], "weight_kg": 2.0},
    ).json()
    assert client.post(f"/api/samples/{sample['id']}/seal", headers=headers).status_code == 200
    assay = client.post(
        "/api/assays",
        headers=headers,
        json={"code": f"ASY-{prefix}-{stamp}", "sample_id": sample["id"], "bench_id": 1},
    ).json()
    assert (
        client.post(
            f"/api/assays/{assay['id']}/complete",
            headers=headers,
            json={"cu_pct": 21.5, "fe_pct": 17.0},
        ).status_code
        == 200
    )
    return lot, sample, assay


def _official_rows(client, headers, sample_id):
    return [
        g
        for g in client.get("/api/grades", headers=headers).json()
        if g["sample_id"] == sample_id
        and g["cert_kind"] == "official"
        and g["status"] == "active"
    ]


def test_duel_bug_dual_grade(clients):
    """双会话抢「双证修链锁」：败方零写正式，败痕入锁册。"""
    client_a, client_b = clients
    h_win = _login(client_a, "admin", "admin123")
    h_lose = _login(client_b, "assayer", "assay123")

    _, sample, assay = _sealed_sample_with_assay(client_a, h_win, "DUEL")

    # 双抢锁键：先手持有，后手必须被拒
    r_win = client_a.post(
        "/api/locks/acquire",
        headers=h_win,
        json={"resource_key": DUEL_LOCK, "reason": "双证修链锁"},
    )
    assert r_win.status_code == 200, r_win.text
    r_lose = client_b.post(
        "/api/locks/acquire",
        headers=h_lose,
        json={"resource_key": DUEL_LOCK, "reason": "双证修链锁"},
    )
    assert r_lose.status_code == 409, r_lose.text

    # 争用输方不得写正式占
    stamp = time.time_ns()
    lose_code = f"GC-DUEL-LOSE-{stamp}"
    r_lose_write = client_b.post(
        "/api/grades/official",
        headers=h_lose,
        json={"code": lose_code, "sample_id": sample["id"], "assay_run_id": assay["id"]},
    )
    assert r_lose_write.status_code == 409, r_lose_write.text
    assert _official_rows(client_b, h_lose, sample["id"]) == []

    # 赢方持锁可写正式，且仅一张
    win_code = f"GC-DUEL-WIN-{stamp}"
    r_win_write = client_a.post(
        "/api/grades/official",
        headers=h_win,
        json={"code": win_code, "sample_id": sample["id"], "assay_run_id": assay["id"]},
    )
    assert r_win_write.status_code == 200, r_win_write.text
    rows = _official_rows(client_a, h_win, sample["id"])
    assert [g["code"] for g in rows] == [win_code]

    # 败痕在锁册：同一锁键有一条 deny
    lock_rows = client_a.get("/api/locks", headers=h_win).json()
    denies = [
        r for r in lock_rows if r["resource_key"] == DUEL_LOCK and r["action"] == "deny"
    ]
    assert denies, "争用输方须在锁册留痕"
    assert any(r["holder"] == "assayer" for r in denies)

    # 释放后锁册清零占用
    assert client_a.post(
        "/api/locks/release", headers=h_win, json={"resource_key": DUEL_LOCK}
    ).status_code == 200
    active = client_a.get("/api/locks/active", headers=h_win).json()
    assert not [x for x in active if x["resource_key"] == DUEL_LOCK]

    # 释放后原输方再试：同样已有正式证，第二 formal 仍硬拒，正式行零增
    r_lose_again = client_b.post(
        "/api/grades/official",
        headers=h_lose,
        json={"code": lose_code, "sample_id": sample["id"], "assay_run_id": assay["id"]},
    )
    assert r_lose_again.status_code == 409, r_lose_again.text
    assert [g["code"] for g in _official_rows(client_b, h_lose, sample["id"])] == [win_code]
