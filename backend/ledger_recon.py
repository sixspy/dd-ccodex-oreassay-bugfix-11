"""对账独篇 — 跨文件账实联查（只读，勿复用功能写路径）。

本卷缺陷「双证未拒写埋雷」的对账锚单列于此：只清点账实、不写账、不占锁、
不出证。功能写路径（出证、封样、化验、锁）一律不得复用本模块的对账口径，
反之对账单也不复用证线词。
"""
from __future__ import annotations

import sqlite3

WRITE_PATH_NOTE = "只读对账；不写账、不占锁、不出证、不升正。"


def official_row_count(conn: sqlite3.Connection) -> int:
    """账上行数：active official 的物理行数（叠账会虚高）。"""
    return conn.execute(
        "SELECT COUNT(*) c FROM grade_certs WHERE cert_kind='official' AND status='active'"
    ).fetchone()["c"]


def official_sample_count(conn: sqlite3.Connection) -> int:
    """齐套样本数：按矿样去重，叠账只算一份，禁假绿。"""
    return conn.execute(
        "SELECT COUNT(DISTINCT sample_id) c FROM grade_certs "
        "WHERE cert_kind='official' AND status='active'"
    ).fetchone()["c"]


def conflict_samples(conn: sqlite3.Connection) -> list[dict]:
    """叠账样本：同一矿样并行多于一条 active official 的账实差异清单。"""
    rows = conn.execute(
        "SELECT sample_id, COUNT(*) c FROM grade_certs "
        "WHERE cert_kind='official' AND status='active' "
        "GROUP BY sample_id HAVING COUNT(*) > 1 ORDER BY sample_id"
    ).fetchall()
    return [{"sample_id": r["sample_id"], "official_rows": r["c"]} for r in rows]


def conflict_sample_count(conn: sqlite3.Connection) -> int:
    return len(conflict_samples(conn))


def sample_counts(conn: sqlite3.Connection) -> dict[int, int]:
    rows = conn.execute(
        "SELECT sample_id, COUNT(*) c FROM grade_certs "
        "WHERE cert_kind='official' AND status='active' GROUP BY sample_id"
    ).fetchall()
    return {r["sample_id"]: r["c"] for r in rows}


def annotate(conn: sqlite3.Connection, items: list[dict], key: str = "sample_id") -> list[dict]:
    """给任意台账行补对账标记：official_row_count / official_dup。"""
    counts = sample_counts(conn)
    for item in items:
        sid = item.get(key)
        n = counts.get(sid, 0)
        item["official_row_count"] = n
        item["official_dup"] = n > 1
    return items


def lot_counts(conn: sqlite3.Connection) -> dict[int, dict]:
    """按矿批清点：齐套样本数、账上行数、是否叠账。"""
    lot_samples = conn.execute(
        """
        SELECT ss.lot_id, gc.sample_id, COUNT(*) c
        FROM grade_certs gc JOIN sample_seals ss ON ss.id = gc.sample_id
        WHERE gc.cert_kind='official' AND gc.status='active'
        GROUP BY ss.lot_id, gc.sample_id
        """
    ).fetchall()
    out: dict[int, dict] = {}
    for r in lot_samples:
        slot = out.setdefault(r["lot_id"], {"official_sample_count": 0, "official_row_count": 0, "official_dup": False})
        slot["official_sample_count"] += 1
        slot["official_row_count"] += r["c"]
        if r["c"] > 1:
            slot["official_dup"] = True
    return out


def annotate_lots(conn: sqlite3.Connection, items: list[dict]) -> list[dict]:
    counts = lot_counts(conn)
    for item in items:
        slot = counts.get(item.get("id"), {})
        item["official_sample_count"] = slot.get("official_sample_count", 0)
        item["official_row_count"] = slot.get("official_row_count", 0)
        item["official_dup"] = slot.get("official_dup", False)
    return items


def summary(conn: sqlite3.Connection) -> dict:
    """对账单总表：行数、齐套、差异三者分开报，禁把叠账并进齐套。"""
    conflicts = conflict_samples(conn)
    return {
        "official_row_count": official_row_count(conn),
        "official_sample_count": official_sample_count(conn),
        "conflict_sample_count": len(conflicts),
        "conflict_samples": conflicts,
        "note": WRITE_PATH_NOTE,
    }
