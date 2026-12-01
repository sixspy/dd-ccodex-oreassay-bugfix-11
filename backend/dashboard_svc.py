"""化验台总览。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from auth import current_user
from db import PRODUCT_META, connect
from ledger_recon import summary
from models import H3_CANDIDATES, SKELETON

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(user=Depends(current_user)):
    with connect() as conn:
        def c(sql: str, args=()) -> int:
            return conn.execute(sql, args).fetchone()[0]

        lots_by = {
            r["status"]: r["c"]
            for r in conn.execute("SELECT status, COUNT(*) c FROM ore_lots GROUP BY status").fetchall()
        }
        samples_sealed = c("SELECT COUNT(*) FROM sample_seals WHERE status='sealed'")
        samples_draft = c("SELECT COUNT(*) FROM sample_seals WHERE status='draft'")
        # 总览走对账独篇：齐套按矿样去重，叠证单列冲突，禁双证假绿。
        recon = summary(conn)
        moisture_locked = c("SELECT COUNT(*) FROM moisture_cuts WHERE status='locked'")
        settle_posted = c("SELECT COUNT(*) FROM settle_tonnes WHERE status='posted'")
        ship_released = c("SELECT COUNT(*) FROM ship_releases WHERE status='released'")
        pending_assay = c("SELECT COUNT(*) FROM assay_runs WHERE status='running'")
        return {
            "product": PRODUCT_META["name"],
            "domain": PRODUCT_META["domain"],
            "sub": PRODUCT_META["sub"],
            "skeleton": SKELETON,
            "h3_candidates": list(H3_CANDIDATES),
            "mines": c("SELECT COUNT(*) FROM mines"),
            "ore_lots": c("SELECT COUNT(*) FROM ore_lots"),
            "lots_by_status": lots_by,
            "samples_sealed": samples_sealed,
            "samples_draft": samples_draft,
            "official_grade_certs": recon["official_sample_count"],
            "official_cert_rows": recon["official_row_count"],
            "official_cert_conflicts": recon["conflict_sample_count"],
            "official_cert_conflict_samples": recon["conflict_samples"],
            "moisture_locked": moisture_locked,
            "settle_posted": settle_posted,
            "ship_released": ship_released,
            "assay_running": pending_assay,
            "open_rejects": c("SELECT COUNT(*) FROM reject_reasays WHERE status='open'"),
            "lab_benches": c("SELECT COUNT(*) FROM lab_benches"),
        }