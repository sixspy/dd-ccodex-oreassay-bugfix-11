"""指纹甲「dual formal no reject」：同样双正式证仍写入正式账。

缺陷：grades_svc 第二 formal 未 raise，同样已有一张 active 正式证时
仍会 INSERT 第二张 official，导致正式证行数与账实漂移。
本测先见红：第二 formal 返回 200，正式行由 1 变 2。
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

DB_FILE = ROOT / "data" / "bug_dual_grade_red.db"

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


def _login(client, username="assayer", password="assay123"):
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


def _active_official_rows(client, headers, sample_id):
    rows = client.get("/api/grades", headers=headers).json()
    return [
        g
        for g in rows
        if g["sample_id"] == sample_id
        and g["cert_kind"] == "official"
        and g["status"] == "active"
    ]


def test_dual_formal_no_reject(client):
    """同样已有正式证时，第二 formal 必拒；正式行零增；禁默默双行、禁混落影子草案。"""
    h = _login(client)
    _, sample, assay = _sealed_sample_with_assay(client, h, "RED")
    stamp = time.time_ns()

    first = client.post(
        "/api/grades/official",
        headers=h,
        json={
            "code": f"GC-RED-A-{stamp}",
            "sample_id": sample["id"],
            "assay_run_id": assay["id"],
        },
    )
    assert first.status_code == 200, first.text

    official_before = len(_active_official_rows(client, h, sample["id"]))
    assert official_before == 1

    second_code = f"GC-RED-B-{stamp}"
    second = client.post(
        "/api/grades/official",
        headers=h,
        json={
            "code": second_code,
            "sample_id": sample["id"],
            "assay_run_id": assay["id"],
        },
    )
    # 第二 formal 须硬拒，不得默默写第二行
    assert second.status_code == 409, second.text
    detail = str(second.json().get("detail", ""))
    assert "正式" in detail or "拒写" in detail

    # 账实：正式行零增，第二代码未落账
    official_after = len(_active_official_rows(client, h, sample["id"]))
    assert official_after == official_before

    rows = client.get("/api/grades", headers=h).json()
    assert not [g for g in rows if g["code"] == second_code]
    # 禁乙路径混用：拒写不得顺手落影子草案
    assert not [
        g
        for g in rows
        if g["sample_id"] == sample["id"] and g["cert_kind"] == "shadow"
    ]


def test_void_then_reassay_reopens_one_formal(client):
    """退样作废后可开复检、重新出一张正式证；作废同窗清空 active official，禁残证续命。"""
    h = _login(client)
    lot, sample, assay = _sealed_sample_with_assay(client, h, "VOID")
    stamp = time.time_ns()
    first = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-VOID-A-{stamp}", "sample_id": sample["id"], "assay_run_id": assay["id"]},
    )
    assert first.status_code == 200, first.text

    r = client.post(
        "/api/rejects",
        headers=h,
        json={"code": f"RJ-VOID-{stamp}", "sample_id": sample["id"], "reason": "封签破损"},
    )
    assert r.status_code == 200, r.text
    assert _active_official_rows(client, h, sample["id"]) == []

    # 复检另取样（退样后新样），封样→化验→出证：同样样只一张正式证。
    sample2 = client.post(
        "/api/samples",
        headers=h,
        json={"code": f"SMP-VOID-2-{stamp}", "lot_id": lot["id"], "weight_kg": 2.0},
    ).json()
    assert client.post(f"/api/samples/{sample2['id']}/seal", headers=h).status_code == 200
    assay2 = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-VOID-2-{stamp}", "sample_id": sample2["id"], "bench_id": 1},
    )
    assert assay2.status_code == 200, assay2.text
    assert (
        client.post(
            f"/api/assays/{assay2.json()['id']}/complete",
            headers=h,
            json={"cu_pct": 22.0, "fe_pct": 17.5},
        ).status_code
        == 200
    )
    second = client.post(
        "/api/grades/official",
        headers=h,
        json={
            "code": f"GC-VOID-B-{stamp}",
            "sample_id": sample2["id"],
            "assay_run_id": assay2.json()["id"],
        },
    )
    assert second.status_code == 200, second.text
    assert len(_active_official_rows(client, h, sample2["id"])) == 1


def test_assay_blocked_while_official_active(client):
    """已有 active 正式证的矿样不得再开第二炉，禁并行第二证。"""
    h = _login(client)
    _, sample, assay = _sealed_sample_with_assay(client, h, "ASSAY")
    stamp = time.time_ns()
    r = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-ASSAY-A-{stamp}", "sample_id": sample["id"], "assay_run_id": assay["id"]},
    )
    assert r.status_code == 200, r.text
    r2 = client.post(
        "/api/assays",
        headers=h,
        json={"code": f"ASY-ASSAY-2-{stamp}", "sample_id": sample["id"], "bench_id": 1},
    )
    assert r2.status_code == 409, r2.text
    assert _active_official_rows(client, h, sample["id"]).__len__() == 1


def test_void_clears_legacy_dual_rows(client):
    """遗留叠证：退样同窗一次作废全部 active official，禁留一张续命。"""
    h = _login(client)
    _, sample, assay = _sealed_sample_with_assay(client, h, "LEGACY")
    stamp = time.time_ns()
    first = client.post(
        "/api/grades/official",
        headers=h,
        json={"code": f"GC-LEG-A-{stamp}", "sample_id": sample["id"], "assay_run_id": assay["id"]},
    )
    assert first.status_code == 200, first.text
    conn = dbmod.connect()
    try:
        conn.execute(
            "INSERT INTO grade_certs(code,sample_id,assay_run_id,cert_kind,status,"
            "cu_grade,fe_grade,au_grade,issued_at,issued_by,note) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (f"GC-LEG-DUP-{stamp}", sample["id"], assay["id"], "official", "active", 21.0, 17.0, 0, time.time(), "legacy", "叠证夹具"),
        )
        conn.commit()
    finally:
        conn.close()
    assert len(_active_official_rows(client, h, sample["id"])) == 2
    r = client.post(
        "/api/rejects",
        headers=h,
        json={"code": f"RJ-LEG-{stamp}", "sample_id": sample["id"], "reason": "叠证清理"},
    )
    assert r.status_code == 200, r.text
    assert _active_official_rows(client, h, sample["id"]) == []
