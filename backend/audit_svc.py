"""审计日志只读。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from auth import current_user
from db import connect, rows_to_list
from ledger_recon import summary

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_audit(
    user=Depends(current_user),
    action: str | None = Query(None),
    limit: int = Query(200, le=500),
):
    with connect() as conn:
        q = "SELECT * FROM audit_logs WHERE 1=1"
        args: list = []
        if action:
            q += " AND action LIKE ?"
            args.append(f"%{action}%")
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return rows_to_list(conn.execute(q, args).fetchall())


@router.get("/grade-guard")
def grade_guard_audit(
    user=Depends(current_user),
    limit: int = Query(200, le=500),
):
    """双证未拒写埋雷的修链审计：拒写/争用留痕 + 账实差异，只读联查。

    口径与对账独篇一致（齐套按矿样去重，叠证单列），禁把叠证并进齐套。
    """
    with connect() as conn:
        denies = rows_to_list(
            conn.execute(
                "SELECT * FROM lock_events WHERE action='deny' ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        )
        blocked = rows_to_list(
            conn.execute(
                "SELECT * FROM audit_logs WHERE action IN "
                "('grade.official.deny','lock.deny') ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        )
        recon = summary(conn)
        return {
            "dual_lock_denies": denies,
            "blocked_writes": blocked,
            "recon": recon,
        }