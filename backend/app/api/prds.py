"""PRD Studio, Claim Locking, Conflict Arbitration, and Approval API routes."""
from __future__ import annotations

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.agents.prd_engine import approve_prd_and_spawn_tickets, arbitrate_conflict
from app.database import get_db
from app.models import ApprovalGate, AuditEvent, ConflictRecord, PRDClaim, PRDDocument
from app.rbac import check_permission
from app.schemas import ClaimLockRequest, ConflictArbitrationRequest, PRDApprovalRequest

router = APIRouter(prefix="/api", tags=["prds"])


@router.get("/prds")
def list_prds(db: Session = Depends(get_db)):
    prds = db.query(PRDDocument).order_by(PRDDocument.id.desc()).all()
    return [
        {
            "id": p.id,
            "case_id": p.case_id,
            "title": p.title,
            "version": p.version,
            "status": p.status,
            "summary": p.summary,
            "open_conflicts": db.query(ConflictRecord)
            .filter(ConflictRecord.prd_id == p.id, ConflictRecord.resolution_status == "open")
            .count(),
        }
        for p in prds
    ]


@router.get("/cases/{case_id}/prd")
def get_case_prd(case_id: int, db: Session = Depends(get_db)):
    prd = db.query(PRDDocument).filter(PRDDocument.case_id == case_id).first()
    if not prd:
        return {"prd": None, "claims": [], "conflicts": []}
    claims = db.query(PRDClaim).filter(PRDClaim.prd_id == prd.id).order_by(PRDClaim.id.asc()).all()
    conflicts = db.query(ConflictRecord).filter(ConflictRecord.prd_id == prd.id).order_by(ConflictRecord.id.desc()).all()
    return {
        "prd": {
            "id": prd.id,
            "case_id": prd.case_id,
            "title": prd.title,
            "version": prd.version,
            "status": prd.status,
            "summary": prd.summary,
        },
        "claims": [
            {
                "id": c.id,
                "claim_code": c.claim_code,
                "section": c.section,
                "statement": c.statement,
                "status": c.status,
                "stakeholder_id": c.stakeholder_id,
                "rationale": c.rationale,
                "version": c.version,
            }
            for c in claims
        ],
        "conflicts": [
            {
                "id": cf.id,
                "existing_claim_id": cf.existing_claim_id,
                "incoming_statement": cf.incoming_statement,
                "incoming_stakeholder_id": cf.incoming_stakeholder_id,
                "conflict_reason": cf.conflict_reason,
                "policy_impact": cf.policy_impact,
                "resolution_status": cf.resolution_status,
                "resolution_notes": cf.resolution_notes,
                "arbitrated_by": cf.arbitrated_by,
            }
            for cf in conflicts
        ],
    }


@router.post("/prd-claims/{claim_id}/status")
def update_claim_status(claim_id: int, req: ClaimLockRequest, db: Session = Depends(get_db)):
    check_permission(req.actor_role, "prd:lock_claim")
    claim = db.get(PRDClaim, claim_id)
    if not claim:
        raise HTTPException(status_code=404, detail="PRD claim not found")
    claim.status = req.status
    prd = db.get(PRDDocument, claim.prd_id)
    if prd:
        db.add(
            AuditEvent(
                case_id=prd.case_id,
                actor_id=req.actor_id,
                actor_role=req.actor_role,
                event_type="prd_claim_status_changed",
                summary=f"Set claim {claim.claim_code} status to '{req.status}'.",
                details_json={"claim_id": claim.id, "claim_code": claim.claim_code},
            )
        )
    db.commit()
    return {"id": claim.id, "claim_code": claim.claim_code, "status": claim.status}


@router.post("/conflicts/{conflict_id}/arbitrate")
def arbitrate(conflict_id: int, req: ConflictArbitrationRequest, db: Session = Depends(get_db)):
    check_permission(req.actor_role, "conflict:arbitrate")
    conflict = db.get(ConflictRecord, conflict_id)
    if not conflict:
        raise HTTPException(status_code=404, detail="Conflict record not found")
    if conflict.resolution_status != "open":
        raise HTTPException(status_code=400, detail="Conflict is already resolved")

    try:
        updated = arbitrate_conflict(
            db,
            conflict=conflict,
            resolution=req.resolution,
            merged_statement=req.merged_statement,
            notes=req.notes,
            actor_id=req.actor_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    gate = (
        db.query(ApprovalGate)
        .filter_by(case_id=conflict.case_id, gate_type="conflict_arbitration", target_ref_id=conflict.id, status="pending")
        .first()
    )
    if gate:
        gate.status = "approved"
        gate.decided_by = req.actor_id
        gate.decision_notes = req.notes
        gate.decided_at = datetime.now(timezone.utc)
        db.commit()

    return {"id": updated.id, "resolution_status": updated.resolution_status, "arbitrated_by": updated.arbitrated_by}


@router.post("/prds/{prd_id}/approve")
def approve_prd(prd_id: int, req: PRDApprovalRequest, db: Session = Depends(get_db)):
    check_permission(req.actor_role, "prd:approve")
    prd = db.get(PRDDocument, prd_id)
    if not prd:
        raise HTTPException(status_code=404, detail="PRD not found")

    if req.decision == "request_changes":
        prd.status = "draft"
        db.add(
            AuditEvent(
                case_id=prd.case_id,
                actor_id=req.actor_id,
                actor_role=req.actor_role,
                event_type="prd_changes_requested",
                summary=f"PRD changes requested by {req.actor_id}: {req.notes}",
                details_json={"notes": req.notes},
            )
        )
        db.commit()
        return {"prd_id": prd.id, "status": prd.status, "tickets": []}

    try:
        tickets = approve_prd_and_spawn_tickets(db, prd=prd, actor_id=req.actor_id, notes=req.notes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    gate = (
        db.query(ApprovalGate)
        .filter_by(case_id=prd.case_id, gate_type="prd_approval", target_ref_id=prd.id, status="pending")
        .first()
    )
    if gate:
        gate.status = "approved"
        gate.decided_by = req.actor_id
        gate.decision_notes = req.notes
        gate.decided_at = datetime.now(timezone.utc)
        db.commit()

    return {
        "prd_id": prd.id,
        "status": prd.status,
        "tickets": [{"ticket_key": t.ticket_key, "title": t.title, "status": t.status} for t in tickets],
    }
