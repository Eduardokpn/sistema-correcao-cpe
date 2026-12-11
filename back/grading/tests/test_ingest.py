"""Ingest tests: feed a ResultsByQuestion sheet + metadata, assert DB rows.

The sheet mirrors what the OMR pipeline writes: a `question` column, a leading
`score` row, answer-key meta columns (Área, Subárea, Gabarito) carried over, and
one column per graded sheet holding verdicts like 'correct-E' / 'incorrect-C' /
'unmarked'. Each sheet must belong to a student already in `alunos`.
"""
import io
from datetime import date

import pytest

from db.models import (
    STATUS_ACERTO,
    STATUS_EM_BRANCO,
    STATUS_ERRO,
    Avaliacao,
    Questao,
    Resposta,
    Resultado,
)
from db.repositories import long_format_dataframe
from db.tests.factories import make_aluno
from grading.ingest import (
    SheetMetadata,
    ingest_results_by_question,
    ingest_results_csv,
    sheet_identifier,
)
from grading.results import load_results_by_question

RESULTS_CSV = """question,Área,Subárea,Gabarito,giovanna_santos.png,pedro_alves.png
score,,,,2.0,1.0
q1,Matemática,Álgebra,E,correct-E,incorrect-C
q2,Linguagem e Códigos,Português,B,correct-B,unmarked
q3,Ciências da Natureza,Química,A,unmarked,correct-A
"""


@pytest.fixture
def alunos(session):
    return {
        "giovanna": make_aluno(session, "Giovanna Santos", "2026001", turno="Vespertino"),
        "pedro": make_aluno(session, "Pedro Álves", "2026002", turno="Vespertino"),
    }


def _metadata(**extra):
    return SheetMetadata(exam_name="Simulado 1", exam_applied_on=date(2026, 3, 1), **extra)


def _results_frame(text=RESULTS_CSV):
    return load_results_by_question(io.StringIO(text))


def _respostas(session, aluno):
    resultado = session.query(Resultado).filter_by(id_aluno=aluno.id).one()
    return {r.questao.numero: r for r in resultado.respostas}


def test_ingest_creates_results_and_answers(session, alunos):
    outcome = ingest_results_by_question(session, _results_frame(), _metadata())
    session.commit()

    assert outcome.warnings == []
    assert outcome.sheets == ["giovanna_santos.png", "pedro_alves.png"]
    assert outcome.students == ["Giovanna Santos", "Pedro Álves"]
    assert session.query(Avaliacao).count() == 1
    assert session.query(Resultado).count() == 2
    # 3 questions shared by the two students
    assert session.query(Questao).count() == 3
    assert session.query(Resposta).count() == 6


def test_statuses_and_marks(session, alunos):
    ingest_results_by_question(session, _results_frame(), _metadata())
    session.commit()

    giovanna = _respostas(session, alunos["giovanna"])
    assert (giovanna[1].status, giovanna[1].alternativa) == (STATUS_ACERTO, "E")
    assert giovanna[3].status == STATUS_EM_BRANCO
    pedro = _respostas(session, alunos["pedro"])
    assert (pedro[1].status, pedro[1].alternativa) == (STATUS_ERRO, "C")
    assert pedro[3].status == STATUS_ACERTO


def test_answer_key_and_area_stored_on_questions(session, alunos):
    ingest_results_by_question(session, _results_frame(), _metadata())
    session.commit()

    q1 = session.query(Questao).filter_by(numero=1).one()
    # The subárea has no column in the database; it must not be taken for the área
    assert (q1.gabarito, q1.disciplina) == ("E", "Matemática")


def test_subarea_before_area_is_not_taken_for_the_area(session, alunos):
    text = RESULTS_CSV.replace("Área,Subárea", "Subárea,Área").replace(
        "Matemática,Álgebra", "Álgebra,Matemática"
    )
    ingest_results_by_question(session, _results_frame(text), _metadata())
    session.commit()
    assert session.query(Questao).filter_by(numero=1).one().disciplina == "Matemática"


def test_scores_become_the_nota(session, alunos):
    ingest_results_by_question(session, _results_frame(), _metadata())
    session.commit()
    assert session.query(Resultado).filter_by(id_aluno=alunos["giovanna"].id).one().nota == 2


def test_ingested_data_reads_back_as_long_format(session, alunos):
    ingest_results_by_question(session, _results_frame(), _metadata())
    session.commit()

    frame = long_format_dataframe(session)
    assert len(frame) == 6
    giovanna = frame[frame["Nome do Aluno"] == "Giovanna Santos"].sort_values("Número da questão")
    assert list(giovanna["Resultado"]) == ["Acerto", "Acerto", "Não Respondeu"]
    assert list(giovanna["Turma"]) == ["Vespertino"] * 3


def test_ingest_from_csv_buffer(session, alunos):
    ingest_results_csv(session, io.StringIO(RESULTS_CSV), _metadata())
    session.commit()
    assert session.query(Resposta).count() == 6


def test_students_given_by_ra_or_name(session, alunos):
    other = make_aluno(session, "Outra Pessoa", "2026003")
    outcome = ingest_results_by_question(
        session,
        _results_frame(),
        # The RA wins over the file name; a name works too
        _metadata(students={"giovanna_santos.png": "2026003", "pedro_alves.png": "pedro alves"}),
    )
    session.commit()
    assert outcome.students == ["Outra Pessoa", "Pedro Álves"]
    assert session.query(Resultado).filter_by(id_aluno=other.id).count() == 1


def test_sheet_of_an_unknown_student_is_not_saved(session, alunos):
    outcome = ingest_results_by_question(
        session, _results_frame(), _metadata(students={"pedro_alves.png": "9999999"})
    )
    session.commit()

    assert outcome.sheets == ["giovanna_santos.png"]
    assert outcome.skipped == 1
    assert len(outcome.warnings) == 1
    assert outcome.warnings[0].startswith("pedro_alves.png: nenhum aluno com o RA ou nome")
    assert "não foi salva" in outcome.warnings[0]
    assert session.query(Resultado).count() == 1


def test_two_sheets_of_one_student_keep_the_last(session, alunos):
    outcome = ingest_results_by_question(
        session, _results_frame(), _metadata(students={"pedro_alves.png": "2026001"})
    )
    session.commit()

    assert outcome.sheets == ["pedro_alves.png"]
    assert outcome.skipped == 1
    assert "são do mesmo aluno" in outcome.warnings[0]
    resultado = session.query(Resultado).one()
    assert resultado.id_aluno == alunos["giovanna"].id
    assert resultado.nota == 1


def test_sheet_identifier_from_file_name():
    assert sheet_identifier("2026001.jpg") == "2026001"
    assert sheet_identifier("Ana_Lima-Souza.png") == "Ana Lima Souza"


def test_student_name_from_file_formats_full_names():
    from grading.results import student_name_from_file

    # Underscores -> spaces, title-case, Portuguese connectors stay lowercase
    assert (
        student_name_from_file("Ana_Carolina_Matias_de_Melo.jpg")
        == "Ana Carolina Matias de Melo"
    )
    assert student_name_from_file("Joao-Pedro-da-Silva.png") == "Joao Pedro da Silva"
    assert student_name_from_file("MARIA.png") == "Maria"
    # A connector as the first word is still capitalised
    assert student_name_from_file("do_Carmo_Souza.png") == "Do Carmo Souza"


def test_blank_sheets_names_only_the_unread_ones():
    import io

    from grading.results import blank_sheets, load_results_by_question

    frame = load_results_by_question(
        io.StringIO(
            "question,Gabarito,lida.png,vazia.png,nao_lida.png\n"
            "score,,1.0,0.0,0\n"
            "q1,E,correct-E,unmarked,\n"
            "q2,B,unmarked,unmarked,\n"
        )
    )
    assert blank_sheets(frame) == ["vazia.png", "nao_lida.png"]
