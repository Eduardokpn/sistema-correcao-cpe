"""Repository tests: persist graded sheets and read them back as long format.

The long-format shape asserted here is the contract the dashboard charts
consume (Nome do Aluno, Turma, Área, Número da questão, Questão, Resposta do
aluno, Resultado with Acerto/Erro/Não Respondeu).
"""
from datetime import date

import pandas as pd

from db.models import (
    STATUS_ACERTO,
    STATUS_EM_BRANCO,
    STATUS_ERRO,
    Aluno,
    Avaliacao,
    Questao,
    Resposta,
    Resultado,
)
from db.repositories import (
    ACERTO,
    ERRO,
    LONG_FORMAT_COLUMNS,
    NAO_RESPONDEU,
    AnswerInput,
    SheetInput,
    delete_exam,
    long_format_dataframe,
    long_format_rows,
    persist_graded_sheet,
)
from db.tests.factories import make_aluno


def _sheet_input(aluno, marked_first, status_first, score=None):
    """One two-question sheet for a Matemática/Português simulado."""
    return SheetInput(
        aluno=aluno,
        exam_name="Simulado 1",
        score=score,
        exam_applied_on=date(2026, 3, 1),
        answers=[
            AnswerInput(1, marked_first, status_first, correct_answer="E", subject="Matemática"),
            AnswerInput(2, "-", STATUS_EM_BRANCO, correct_answer="B", subject="Linguagens"),
        ],
    )


def test_persist_creates_the_rows(session):
    aluno = make_aluno(session, "Aluno A", "1")
    resultado = persist_graded_sheet(session, _sheet_input(aluno, "E", STATUS_ACERTO))
    session.commit()

    assert session.query(Avaliacao).one().tipo == "simulado"
    assert session.query(Avaliacao).one().quantidade_questoes == 2
    assert session.query(Questao).count() == 2
    assert session.query(Resposta).count() == 2
    assert resultado.status == "corrigido"
    assert resultado.data_correcao is not None
    # Without a score from the pipeline, the nota is the number of acertos
    assert resultado.nota == 1
    # A blank answer is stored without an alternativa
    blank = session.query(Resposta).filter_by(status=STATUS_EM_BRANCO).one()
    assert blank.alternativa is None


def test_long_format_matches_chart_contract(session):
    a = make_aluno(session, "Aluno A", "1", turno="vespertino")
    b = make_aluno(session, "Aluno B", "2", turno="Noturno")
    persist_graded_sheet(session, _sheet_input(a, "E", STATUS_ACERTO))
    persist_graded_sheet(session, _sheet_input(b, "C", STATUS_ERRO))
    session.commit()

    frame = long_format_dataframe(session)
    assert list(frame.columns)[: len(LONG_FORMAT_COLUMNS)] == LONG_FORMAT_COLUMNS
    assert len(frame) == 4

    aluno_a = frame[frame["Nome do Aluno"] == "Aluno A"].sort_values("Número da questão")
    assert list(aluno_a["Resultado"]) == [ACERTO, NAO_RESPONDEU]
    assert list(aluno_a["Área"]) == ["Matemática", "Linguagens"]
    # Turma is the turno of the enrolment, written the same way for everyone
    assert list(aluno_a["Turma"]) == ["Vespertino", "Vespertino"]
    assert list(aluno_a["Resposta do aluno"]) == ["E", "-"]
    assert list(aluno_a["RA"]) == ["1", "1"]

    aluno_b = frame[frame["Nome do Aluno"] == "Aluno B"].sort_values("Número da questão")
    assert aluno_b.iloc[0]["Resultado"] == ERRO
    assert aluno_b.iloc[0]["Turma"] == "Noturno"


def test_student_without_enrolment_has_no_turma(session):
    aluno = make_aluno(session, "Aluno A", "1", turno=None)
    persist_graded_sheet(session, _sheet_input(aluno, "E", STATUS_ACERTO))
    session.commit()
    assert {row["Turma"] for row in long_format_rows(session)} == {"Não informado"}


def test_homonyms_get_their_ra(session):
    persist_graded_sheet(session, _sheet_input(make_aluno(session, "Ana", "1"), "E", STATUS_ACERTO))
    persist_graded_sheet(session, _sheet_input(make_aluno(session, "Ana", "2"), "E", STATUS_ACERTO))
    session.commit()
    assert {row["Nome do Aluno"] for row in long_format_rows(session)} == {"Ana (RA 1)", "Ana (RA 2)"}


def test_regrade_replaces_the_answers(session):
    aluno = make_aluno(session, "Aluno A", "1")
    persist_graded_sheet(session, _sheet_input(aluno, "E", STATUS_ACERTO, score=1.0))
    session.commit()
    persist_graded_sheet(session, _sheet_input(aluno, "C", STATUS_ERRO, score=0.0))
    session.commit()

    # Still one result and two answers - not duplicated
    assert session.query(Resultado).count() == 1
    assert session.query(Resposta).count() == 2
    assert session.query(Resultado).one().nota == 0
    q1 = next(row for row in long_format_rows(session) if row["Número da questão"] == 1)
    assert (q1["Resultado"], q1["Resposta do aluno"]) == (ERRO, "C")


def test_filters_narrow_results(session):
    a = make_aluno(session, "Aluno A", "1", turno="Vespertino")
    b = make_aluno(session, "Aluno B", "2", turno="Noturno")
    persist_graded_sheet(session, _sheet_input(a, "E", STATUS_ACERTO))
    persist_graded_sheet(session, _sheet_input(b, "E", STATUS_ACERTO))
    session.commit()

    rows = long_format_rows(session, subject="Matemática")
    assert len(rows) == 2 and {row["Área"] for row in rows} == {"Matemática"}
    assert {row["Nome do Aluno"] for row in long_format_rows(session, class_id="noturno")} == {"Aluno B"}
    assert len(long_format_rows(session, student_id=a.id)) == 2


def test_empty_dataframe_has_canonical_columns(session):
    frame = long_format_dataframe(session)
    assert isinstance(frame, pd.DataFrame)
    assert list(frame.columns) == LONG_FORMAT_COLUMNS
    assert frame.empty


def test_regrading_replaces_the_answer_key(session):
    aluno = make_aluno(session, "Aluno A", "1")
    persist_graded_sheet(session, _sheet_input(aluno, "E", STATUS_ACERTO))
    corrected = _sheet_input(aluno, "E", STATUS_ERRO)
    corrected.answers[0].correct_answer = "D"
    # A run that carries no key must not wipe the stored one
    corrected.answers[1].correct_answer = None
    persist_graded_sheet(session, corrected)
    session.commit()

    assert session.query(Questao).filter_by(numero=1).one().gabarito == "D"
    assert session.query(Questao).filter_by(numero=2).one().gabarito == "B"


def test_delete_exam_keeps_students(session):
    aluno = make_aluno(session, "Aluno A", "1")
    resultado = persist_graded_sheet(session, _sheet_input(aluno, "E", STATUS_ACERTO))
    session.commit()

    assert delete_exam(session, resultado.id_avaliacao) is True
    session.commit()

    for model in (Avaliacao, Questao, Resultado, Resposta):
        assert session.query(model).count() == 0, model.__tablename__
    assert session.query(Aluno).count() == 1

    import uuid

    assert delete_exam(session, uuid.uuid4()) is False


def test_classes_are_the_turnos_on_the_exam_dates(session):
    from db.models import Matricula
    from db.repositories import list_classes

    # Moved from the vespertino to the noturno after the exam
    aluno = make_aluno(session, "Aluno A", "1", turno="Vespertino", ingresso=date(2025, 2, 1))
    session.add(Matricula(aluno=aluno, turno="noturno", data_ingresso=date(2026, 6, 1)))
    persist_graded_sheet(session, _sheet_input(aluno, "E", STATUS_ACERTO))
    session.commit()
    assert list_classes(session) == ["Vespertino"]
