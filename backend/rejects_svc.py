"""退样复检。"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import current_user, require_roles
from db import audit, connect, row_to_dict, rows_to_list, record_change
from ledger_recon import annotate

router = APIRouter(prefix="/api/rejects", tags=["rejects"])


class RejectBody(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    sample_id: int
    reason: str
    note: str = ""


@router.get("")
def list_rejects(user=Depends(current_user)):
    with connect() as conn:
        rows = rows_to_list(
            conn.execute(
                "SELECT r.*, s.code sample_code FROM reject_reasays r "
                "JOIN sample_seals s ON s.id=r.sample_id ORDER BY r.id DESC"
            ).fetchall()
        )
        annotate(conn, rows)
        return rows


@router.post("")
def reject_reassay(body: RejectBody, user=Depends(require_roles("assayer", "admin"))):
    """已封样退样：同窗作废对应正式品位证（含遗留叠证行），开复检。"""
    with connect() as conn:
        sample = conn.execute("SELECT * FROM sample_seals WHERE id=?", (body.sample_id,)).fetchone()
        if not sample:
            raise HTTPException(404, "矿样不存在")
        if sample["status"] not in ("sealed", "draft"):
            raise HTTPException(409, "样品状态不可退样")
        # void 钩证册须同窗：一次事务内作废该矿样全部 active official，
        # 禁只作废一张留另一张续命（双证未拒写埋雷的收尾）。
        certs = conn.execute(
            "SELECT * FROM grade_certs WHERE sample_id=? AND cert_kind='official' AND status='active' "
            "ORDER BY id DESC",
            (body.sample_id,),
        ).fetchall()
        voided_id = certs[0]["id"] if certs else None
        for cert in certs:
            conn.execute(
                "UPDATE grade_certs SET status='voided', cert_kind='voided' WHERE id=?",
                (cert["id"],),
            )
            record_change(
                conn,
                "grade_certs",
                cert["id"],
                "status",
                "active",
                "voided",
                user["username"],
            )
        conn.execute(
            "UPDATE sample_seals SET status='rejected' WHERE id=?",
            (body.sample_id,),
        )
        cur = conn.execute(
            "INSERT INTO reject_reasays(code,sample_id,voided_cert_id,reason,status,opened_at,opened_by,note) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                body.code,
                body.sample_id,
                voided_id,
                body.reason,
                "open",
                time.time(),
                user["username"],
                body.note,
            ),
        )
        audit(conn, user["username"], "reject.open", body.code, body.reason)
        conn.commit()
        return row_to_dict(conn.execute("SELECT * FROM reject_reasays WHERE id=?", (cur.lastrowid,)).fetchone())