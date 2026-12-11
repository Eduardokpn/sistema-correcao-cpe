"""Reads: the long-format rows the dashboard consumes, and simple lookups.

`long_format_rows` / `long_format_dataframe` produce the contract the charts
expect:

    Nome do Aluno, Turma, Área, Número da questão, Questão, Resposta do aluno,
    Resultado

Turma is the student's turno (from matriculas) when the exam was applied and
Área is the question's disciplina.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Optional

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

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
from db.repositories.alunos import turno_label, turnos_on

# Dashboard-facing Resultado labels (Portuguese), mapped from respostas.status.
ACERTO = "Acerto"
ERRO = "Erro"
NAO_RESPONDEU = "Não Respondeu"

STATUS_TO_RESULTADO = {
    STATUS_ACERTO: ACERTO,
    STATUS_ERRO: ERRO,
    STATUS_EM_BRANCO: NAO_RESPONDEU,
}

# The canonical long-format column order the charts expect
LONG_FORMAT_COLUMNS = [
    "Nome do Aluno",
    "Turma",
    "Área",
    "Número da questão",
    "Questão",
    "Resposta do aluno",
    "Resultado",
]

NOT_INFORMED = "Não informado"


# --------------------------------------------------------------------------- #
# Long format
# --------------------------------------------------------------------------- #
def _answers_query(exam_id=None, student_id=None, subject: Optional[str] = None):
    """Respostas with everything the long format needs loaded up front."""
    resultado = joinedload(Resposta.resultado)
    stmt = (
        select(Resposta)
        .join(Resposta.resultado)
        .join(Resposta.questao)
        .where(Resultado.id_aluno.is_not(None), Resultado.id_avaliacao.is_not(None))
        .options(
            resultado.joinedload(Resultado.aluno).joinedload(Aluno.usuario),
            resultado.joinedload(Resultado.avaliacao),
            joinedload(Resposta.questao),
        )
    )
    if exam_id is not None:
        stmt = stmt.where(Resultado.id_avaliacao == exam_id)
    if student_id is not None:
        stmt = stmt.where(Resultado.id_aluno == student_id)
    if subject is not None:
        stmt = stmt.where(Questao.disciplina == subject)
    return stmt


def long_format_rows(
    session: Session,
    exam_id=None,
    class_id: Optional[str] = None,
    student_id=None,
    subject: Optional[str] = None,
) -> List[Dict[str, object]]:
    """The long-format rows (one dict per answer). class_id is a turno, e.g. 'Noturno'."""
    respostas = session.scalars(_answers_query(exam_id, student_id, subject)).unique().all()
    turnos = turnos_on(
        session,
        (
            (r.resultado.id_aluno, r.resultado.avaliacao.data_aplicacao)
            for r in respostas
        ),
    )
    wanted_turno = turno_label(class_id) if class_id is not None else None

    rows: List[Dict[str, object]] = []
    for resposta in respostas:
        resultado = resposta.resultado
        aluno, avaliacao, questao = resultado.aluno, resultado.avaliacao, resposta.questao
        turno = turnos[(resultado.id_aluno, avaliacao.data_aplicacao)]
        if class_id is not None and turno != wanted_turno:
            continue
        rows.append(
            {
                "Nome do Aluno": aluno.nome,
                "Turma": turno or NOT_INFORMED,
                "Área": questao.disciplina,
                "Número da questão": questao.numero,
                "Questão": f"Q{questao.numero}",
                "Resposta do aluno": resposta.alternativa or "-",
                "Resultado": STATUS_TO_RESULTADO.get(resposta.status, NAO_RESPONDEU),
                # Extra context columns, handy for the API but ignored by charts
                "RA": aluno.ra,
                "Turno": turno,
                "Simulado": avaliacao.nome,
                "_aluno": aluno.id,
            }
        )

    _tell_homonyms_apart(rows)
    rows.sort(key=lambda row: (row["Nome do Aluno"], row["Número da questão"] or 0))
    return rows


def _tell_homonyms_apart(rows: List[Dict[str, object]]) -> None:
    """The charts group by name: two students with one name get their RA added."""
    students_by_name = defaultdict(set)
    for row in rows:
        students_by_name[row["Nome do Aluno"]].add(row["_aluno"])
    for row in rows:
        if len(students_by_name[row["Nome do Aluno"]]) > 1:
            row["Nome do Aluno"] = f"{row['Nome do Aluno']} (RA {row['RA'] or '?'})"
        del row["_aluno"]


def long_format_dataframe(session: Session, **filters) -> pd.DataFrame:
    """Same rows as `long_format_rows`, as a DataFrame with the canonical columns."""
    frame = pd.DataFrame(long_format_rows(session, **filters))
    if frame.empty:
        return pd.DataFrame(columns=LONG_FORMAT_COLUMNS)
    # Guarantee the canonical columns exist and lead, keeping any extras after
    ordered = LONG_FORMAT_COLUMNS + [
        column for column in frame.columns if column not in LONG_FORMAT_COLUMNS
    ]
    return frame[ordered]


# --------------------------------------------------------------------------- #
# Listing and lookup helpers
# --------------------------------------------------------------------------- #
def list_exams(session: Session) -> List[Avaliacao]:
    """Exams in the order they were applied (undated ones last)."""
    return list(
        session.scalars(
            select(Avaliacao).order_by(
                Avaliacao.data_aplicacao.is_(None),
                Avaliacao.data_aplicacao,
                Avaliacao.criado_em,
            )
        )
    )


def list_classes(session: Session) -> List[str]:
    """The turnos that sat some exam, e.g. ['Noturno', 'Vespertino'].

    Each result counts with the turno its student had when the exam was
    applied, the same "Turma" the long format shows.
    """
    pairs = session.execute(
        select(Resultado.id_aluno, Avaliacao.data_aplicacao)
        .join(Resultado.avaliacao)
        .where(Resultado.id_aluno.is_not(None))
        .distinct()
    ).all()
    return sorted({turno for turno in turnos_on(session, pairs).values() if turno})


def list_students(session: Session, class_id: Optional[str] = None) -> List[Dict[str, object]]:
    """Students with results: id, name, RA and current turno."""
    alunos = session.scalars(
        select(Aluno)
        .where(Aluno.id.in_(select(Resultado.id_aluno)))
        .options(joinedload(Aluno.usuario))
    ).all()
    turnos = turnos_on(session, ((aluno.id, None) for aluno in alunos))
    students = [
        {"id": aluno.id, "name": aluno.nome, "ra": aluno.ra, "turno": turnos[(aluno.id, None)]}
        for aluno in alunos
    ]
    if class_id is not None:
        students = [s for s in students if s["turno"] == turno_label(class_id)]
    return sorted(students, key=lambda s: s["name"])


def list_subjects(session: Session) -> List[str]:
    """The disciplinas (Áreas) of the stored questions."""
    disciplinas = session.scalars(
        select(Questao.disciplina).where(Questao.disciplina.is_not(None)).distinct()
    )
    return sorted({d.strip() for d in disciplinas if d and d.strip()})


def get_exam(session: Session, exam_id) -> Optional[Avaliacao]:
    return session.get(Avaliacao, exam_id)


def list_questions(session: Session, exam_id) -> List[Questao]:
    """The exam's questions in sheet order."""
    return list(
        session.scalars(
            select(Questao)
            .where(Questao.id_avaliacao == exam_id)
            .order_by(Questao.numero)
        )
    )
