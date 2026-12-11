"""Longitudinal trend tests: a turno across two exams over time."""
from datetime import date

from db.models import STATUS_ACERTO, STATUS_ERRO
from db.repositories import (
    AnswerInput,
    SheetInput,
    class_improvement_over_time,
    persist_graded_sheet,
)
from db.tests.factories import make_aluno


def _sheet(aluno, exam, applied, s1, s2):
    """Two-question sheet: q1 Matemática, q2 Português."""
    return SheetInput(
        aluno=aluno,
        exam_name=exam,
        exam_applied_on=applied,
        answers=[
            AnswerInput(1, "E", s1, correct_answer="E", subject="Matemática"),
            AnswerInput(2, "B", s2, correct_answer="B", subject="Português"),
        ],
    )


def test_trend_ordered_by_application_date(session):
    aluno = make_aluno(session, "Aluno A", "1", turno="Noturno")
    # Created out of order: the trend follows data_aplicacao
    persist_graded_sheet(session, _sheet(aluno, "Simulado 2", date(2026, 5, 1), STATUS_ACERTO, STATUS_ACERTO))
    persist_graded_sheet(session, _sheet(aluno, "Simulado 1", date(2026, 3, 1), STATUS_ERRO, STATUS_ERRO))
    session.commit()

    points = class_improvement_over_time(session, "Noturno")
    assert [p.exam_name for p in points] == ["Simulado 1", "Simulado 2"]
    assert points[0].summary.taxa_acerto == 0.0
    assert points[1].summary.taxa_acerto == 100.0


def test_trend_has_per_subject_breakdown(session):
    aluno = make_aluno(session, "Aluno A", "1", turno="Noturno")
    persist_graded_sheet(session, _sheet(aluno, "Simulado 1", date(2026, 3, 1), STATUS_ACERTO, STATUS_ERRO))
    session.commit()

    (point,) = class_improvement_over_time(session, "noturno")
    assert point.by_subject == {"Matemática": 100.0, "Português": 0.0}


def test_trend_skips_exams_the_turno_did_not_sit(session):
    noturno = make_aluno(session, "Aluno A", "1", turno="Noturno")
    vespertino = make_aluno(session, "Aluno Z", "2", turno="Vespertino")
    persist_graded_sheet(session, _sheet(noturno, "Simulado 1", date(2026, 3, 1), STATUS_ACERTO, STATUS_ACERTO))
    persist_graded_sheet(session, _sheet(vespertino, "Simulado 2", date(2026, 5, 1), STATUS_ACERTO, STATUS_ACERTO))
    session.commit()

    assert [p.exam_name for p in class_improvement_over_time(session, "Noturno")] == ["Simulado 1"]
