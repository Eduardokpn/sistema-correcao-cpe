"""Aggregations behind the four teacher questions.

Built on the long-format rows from db.repositories.queries, so the numbers
always match what the dashboard charts show. A "class" is a turno.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from db.repositories.queries import (
    ACERTO,
    ERRO,
    NAO_RESPONDEU,
    list_exams,
    long_format_rows,
)


@dataclass
class PerformanceSummary:
    """Verdict tally + accuracy for a slice of answers."""

    total: int
    acertos: int
    erros: int
    em_branco: int
    taxa_acerto: float  # percentage 0..100

    @classmethod
    def from_rows(cls, rows: Iterable[Dict[str, object]]) -> "PerformanceSummary":
        rows = list(rows)
        total = len(rows)
        acertos = sum(1 for row in rows if row["Resultado"] == ACERTO)
        erros = sum(1 for row in rows if row["Resultado"] == ERRO)
        em_branco = sum(1 for row in rows if row["Resultado"] == NAO_RESPONDEU)
        taxa = round(acertos / total * 100, 1) if total else 0.0
        return cls(total, acertos, erros, em_branco, taxa)


def student_performance_in_subject(
    session: Session, student_id, subject: str
) -> PerformanceSummary:
    """Q1: how a student did in a given área (disciplina), across all their exams."""
    rows = long_format_rows(session, student_id=student_id, subject=subject)
    return PerformanceSummary.from_rows(rows)


def student_performance_in_exam(session: Session, student_id, exam_id) -> PerformanceSummary:
    """Q2: how a student did in a given exam."""
    rows = long_format_rows(session, student_id=student_id, exam_id=exam_id)
    return PerformanceSummary.from_rows(rows)


def class_performance_in_exam(session: Session, class_id: str, exam_id) -> PerformanceSummary:
    """Q3: how a whole turno did in a given exam."""
    rows = long_format_rows(session, class_id=class_id, exam_id=exam_id)
    return PerformanceSummary.from_rows(rows)


@dataclass
class TrendPoint:
    """One exam's accuracy for a turno, with the time axis attached."""

    exam_id: object
    exam_name: str
    applied_on: Optional[date]
    summary: PerformanceSummary
    # Per-área accuracy for this exam: {área: taxa_acerto}
    by_subject: Dict[str, float] = field(default_factory=dict)


def class_improvement_over_time(session: Session, class_id: str) -> List[TrendPoint]:
    """Q4: is the turno improving over time - overall and per área.

    One point per exam the turno sat, in the order the exams were applied.
    """
    rows = long_format_rows(session, class_id=class_id)
    rows_by_exam: Dict[str, List[Dict[str, object]]] = {}
    for row in rows:
        rows_by_exam.setdefault(row["Simulado"], []).append(row)

    points: List[TrendPoint] = []
    for exam in list_exams(session):
        exam_rows = rows_by_exam.pop(exam.nome, None)
        if not exam_rows:
            # The turno did not sit this exam - skip it from the trend
            continue
        by_subject: Dict[str, float] = {}
        for subject in sorted({row["Área"] for row in exam_rows if row["Área"]}):
            by_subject[subject] = PerformanceSummary.from_rows(
                row for row in exam_rows if row["Área"] == subject
            ).taxa_acerto
        points.append(
            TrendPoint(
                exam_id=exam.id,
                exam_name=exam.nome,
                applied_on=exam.data_aplicacao,
                summary=PerformanceSummary.from_rows(exam_rows),
                by_subject=by_subject,
            )
        )
    return points
