"""The four teacher questions: performance summaries and the turno trend."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api import schemas
from api.deps import get_db
from db import repositories as repo

router = APIRouter()


@router.get("/performance/student-subject", response_model=schemas.PerformanceOut)
def student_subject(student_id: UUID, subject_id: str, db: Session = Depends(get_db)):
    """subject_id is the área's name (the questions' disciplina)."""
    summary = repo.student_performance_in_subject(db, student_id, subject_id)
    return _performance_out(summary)


@router.get("/performance/student-exam", response_model=schemas.PerformanceOut)
def student_exam(student_id: UUID, exam_id: UUID, db: Session = Depends(get_db)):
    summary = repo.student_performance_in_exam(db, student_id, exam_id)
    return _performance_out(summary)


@router.get("/performance/class-exam", response_model=schemas.PerformanceOut)
def class_exam(class_id: str, exam_id: UUID, db: Session = Depends(get_db)):
    """class_id is a turno, e.g. Noturno."""
    summary = repo.class_performance_in_exam(db, class_id, exam_id)
    return _performance_out(summary)


@router.get("/trends/class/{class_id}", response_model=schemas.TrendOut)
def class_trend(class_id: str, db: Session = Depends(get_db)):
    """class_id is a turno, e.g. Noturno."""
    points = repo.class_improvement_over_time(db, class_id)
    return schemas.TrendOut(
        class_id=class_id,
        points=[
            schemas.SubjectTrendPoint(
                exam_id=p.exam_id,
                exam_name=p.exam_name,
                applied_on=p.applied_on,
                overall=_performance_out(p.summary),
                by_subject=p.by_subject,
            )
            for p in points
        ],
    )


def _performance_out(summary: repo.PerformanceSummary) -> schemas.PerformanceOut:
    return schemas.PerformanceOut(
        total=summary.total,
        acertos=summary.acertos,
        erros=summary.erros,
        em_branco=summary.em_branco,
        taxa_acerto=summary.taxa_acerto,
    )
