"""指纹乙「dual formal no reject」：总览把双证当假绿。

缺陷：dashboard_svc 以 grade_certs 行数计正式证，同样叠了两张 official
时把 2 当齐套绿；正确口径按矿样去重，并把叠证单列为冲突。
本测先见红：叠证插入后 official_grade_certs 由 1 涨到 2，无冲突字段。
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

DB_FILE = ROOT / "data" / "bug_dual_grade_fake.db"

from app import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    prev = dbmod.DB_PATH
    dbmod.DB_PATH = DB_FILE
    if DB_FILE.exists():
        DB_FILE.unlink()
    dbmod.init_db()
    with TestClient(app) as c:
        yield c
    dbmod.DB_PATH = prev
    for suffix in ("", "-wal", "-shm", "-journal"):
        p = DB_FILE.with_name(DB_FILE.name + suffix)
        if p.exists():
            p.unlink()


def _login(client, username="admin", password="admin123"):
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
    r = client.post(f"/api/samples/{sample['id']}/seal", headers=headers)
    assert r.status_code == 200, r.text
    assay = client.post(
        "/api/assays",
        headers=headers,
        json={"code": f"ASY-{prefix}-{stamp}", "sample_id": sample["id"], "bench_id": 1},
    ).json()
    r = client.post(
        f"/api/assays/{assay['id']}/complete",
        headers=headers,
        json={"cu_pct": 21.5, "fe_pct": 17.0},
    )
    assert r.status_code == 200, r.text
    return lot, sample, assay


def _insert_legacy_dual_row(sample_id: int, assay_id: int, code: str) -> None:
    """夹具级旁路：直插第二张 active official，模拟旧埋雷遗留的账实漂移。"""
    conn = dbmod.connect()
    try:
        conn.execute(
            "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,"
            "cu_grade,fe_grade,au_grade,issued_at,issued_by,note) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (code, sample_id, assay_id, "official", "active", 21.6, 17.1, 0, time.time(), "legacy", "叠证夹具"),
        )
        conn.commit()
    finally:
        conn.close()


def test_dashboard_dual_certs_not_fake_green(client):
    h = _login(client)
    _, sample, assay = _sealed_sample_with_assay(client, h, "FAKE")
    stamp = time.time_ns()
    first = client.post(
        "/api/grades/official",
        headers=h,
        json={
            "code": f"GC-FAKE-A-{stamp}",
            "sample_id": sample["id"],
            "assay_run_id": assay["id"],
        },
    )
    assert first.status_code == 200, first.text

    before = client.get("/api/dashboard", headers=h).json()
    _insert_legacy_dual_row(sample["id"], assay["id"], f"GC-FAKE-DUP-{stamp}")
    after = client.get("/api/dashboard", headers=h).json()

    # 总览口径按矿样去重：叠证不得让正式证齐套数涨绿
    assert after["official_grade_certs"] == before["official_grade_certs"]
    # 双证必须单列为冲突，不得假绿
    assert after["official_cert_conflicts"] == before["official_cert_conflicts"] + 1
    assert after["official_cert_rows"] == before["official_cert_rows"] + 1

    # 品位证账：同样两张 official 须打叠证标记，禁品位证页叠证冒绿
    rows = client.get("/api/grades", headers=h).json()
    target = [
        g
        for g in rows
        if g["sample_id"] == sample["id"]
        and g["cert_kind"] == "official"
        and g["status"] == "active"
    ]
    assert len(target) == 2
    assert all(g["official_count"] == 2 for g in target)
    assert all(g["dup_official"] for g in target)
