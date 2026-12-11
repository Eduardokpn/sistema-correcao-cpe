"""Builders for the corujao-owned rows the tests need (users, students, enrolments)."""
from datetime import date

from db.models import Aluno, Matricula, Usuario


def make_aluno(session, nome, ra, turno="Noturno", ingresso=date(2026, 2, 1)):
    """A student with a name (usuarios), an RA (alunos) and one enrolment (matriculas)."""
    aluno = Aluno(usuario=Usuario(nome=nome, email=f"{ra}@teste.local"), ra=ra)
    session.add(aluno)
    if turno is not None:
        session.add(Matricula(aluno=aluno, turno=turno, data_ingresso=ingresso))
    session.flush()
    return aluno
