"""Finding a sheet's student by RA or name, and the turno used as Turma."""
from datetime import date

from db.models import Matricula
from db.repositories import AlunoIndex, normalize_name, turno_label, turno_on
from db.tests.factories import make_aluno


def test_finds_by_ra_even_with_separators(session):
    aluno = make_aluno(session, "Ana Lima", "2026001")
    index = AlunoIndex(session)
    assert index.find("2026001").aluno is aluno
    assert index.find(" 2026-001 ").aluno is aluno


def test_finds_by_name_ignoring_accents_case_and_separators(session):
    aluno = make_aluno(session, "Ana Lúcia  Lima", "2026001")
    index = AlunoIndex(session)
    assert index.find("ana lucia lima").aluno is aluno
    assert index.find("ANA_LÚCIA_LIMA").aluno is aluno


def test_unknown_and_ambiguous_names_are_errors(session):
    make_aluno(session, "João Silva", "2026001")
    make_aluno(session, "Joao Silva", "2026002")
    index = AlunoIndex(session)

    unknown = index.find("Maria Souza")
    assert unknown.aluno is None and "Maria Souza" in unknown.error

    homonym = index.find("joão silva")
    assert homonym.aluno is None and "2 alunos" in homonym.error
    # The RA still tells them apart
    assert index.find("2026002").aluno.ra == "2026002"
    assert index.find("  ").error == "sem RA ou nome do aluno"


def test_normalize_name():
    assert normalize_name("  Ana_Lúcia  SILVA ") == "ana lucia silva"


def test_turno_label():
    assert turno_label(" noturno ") == "Noturno"
    assert turno_label("VESPERTINO") == "Vespertino"
    assert turno_label("") is None and turno_label(None) is None


def test_turno_on_the_exam_date():
    matriculas = [
        Matricula(turno="vespertino", data_ingresso=date(2025, 2, 1)),
        Matricula(turno="noturno", data_ingresso=date(2026, 2, 1)),
        Matricula(turno=None, data_ingresso=date(2026, 6, 1)),
    ]
    assert turno_on(matriculas, date(2025, 9, 1)) == "Vespertino"
    assert turno_on(matriculas, date(2026, 3, 1)) == "Noturno"
    # No date, or a date before every enrolment: the latest enrolment
    assert turno_on(matriculas, None) == "Noturno"
    assert turno_on(matriculas, date(2020, 1, 1)) == "Noturno"
    assert turno_on([], None) is None
