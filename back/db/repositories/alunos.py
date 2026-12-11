"""Finding the student of a sheet and the turno that serves as their "Turma".

A sheet is identified by an RA or a name, typed in the UI or taken from the
image's file name. The RA is unique; a name only counts when exactly one
student has it (accents, case and extra spaces ignored).
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from db.models import Aluno, Matricula


def normalize_name(text: str) -> str:
    """'  Ana_Lúcia  SILVA ' -> 'ana lucia silva'."""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(re.sub(r"[_\-]+", " ", text).casefold().split())


@dataclass
class AlunoMatch:
    aluno: Optional[Aluno] = None
    # Why no student was picked, in Portuguese for the UI
    error: Optional[str] = None


class AlunoIndex:
    """Every student, looked up by RA or by name. Built once per grading run."""

    def __init__(self, session: Session):
        alunos = session.scalars(select(Aluno).options(joinedload(Aluno.usuario))).all()
        self.by_ra: Dict[str, Aluno] = {}
        self.by_name: Dict[str, List[Aluno]] = defaultdict(list)
        for aluno in alunos:
            if aluno.ra and aluno.ra.strip():
                self.by_ra[aluno.ra.strip()] = aluno
            if aluno.usuario is not None and (aluno.usuario.nome or "").strip():
                self.by_name[normalize_name(aluno.usuario.nome)].append(aluno)

    def find(self, identifier: Optional[str]) -> AlunoMatch:
        text = (identifier or "").strip()
        if not text:
            return AlunoMatch(error="sem RA ou nome do aluno")

        for ra in (text, re.sub(r"[\s._\-]+", "", text)):
            if ra in self.by_ra:
                return AlunoMatch(aluno=self.by_ra[ra])

        candidates = self.by_name.get(normalize_name(text), [])
        if len(candidates) == 1:
            return AlunoMatch(aluno=candidates[0])
        if not candidates:
            return AlunoMatch(error=f"nenhum aluno com o RA ou nome “{text}”")
        return AlunoMatch(
            error=f"“{text}” é o nome de {len(candidates)} alunos; informe o RA"
        )


# --------------------------------------------------------------------------- #
# Turno
# --------------------------------------------------------------------------- #
def turno_label(turno: Optional[str]) -> Optional[str]:
    """'noturno' / 'NOTURNO ' -> 'Noturno' (the corujao compares turnos lowercased)."""
    text = " ".join((turno or "").split())
    return text[:1].upper() + text[1:].lower() if text else None


def _ingresso(matricula: Matricula) -> date:
    if matricula.data_ingresso is not None:
        return matricula.data_ingresso
    if matricula.criado_em is not None:
        return matricula.criado_em.date()
    return date.min


def turno_on(matriculas: Iterable[Matricula], when: Optional[date]) -> Optional[str]:
    """The student's turno on a date: the latest enrolment started by then.

    Without a date, or with no enrolment started by then, it is the latest
    enrolment, the same one the corujao treats as current.
    """
    with_turno = [m for m in matriculas if turno_label(m.turno)]
    if not with_turno:
        return None
    started = [m for m in with_turno if when is not None and _ingresso(m) <= when]
    chosen = max(started or with_turno, key=_ingresso)
    return turno_label(chosen.turno)


def load_matriculas(session: Session, aluno_ids: Iterable) -> Dict[object, List[Matricula]]:
    """Enrolments grouped by student, in one query."""
    ids = list({aluno_id for aluno_id in aluno_ids if aluno_id is not None})
    grouped: Dict[object, List[Matricula]] = defaultdict(list)
    if not ids:
        return grouped
    for matricula in session.scalars(select(Matricula).where(Matricula.id_aluno.in_(ids))):
        grouped[matricula.id_aluno].append(matricula)
    return grouped


def turnos_on(
    session: Session, pairs: Iterable[Tuple[object, Optional[date]]]
) -> Dict[Tuple[object, Optional[date]], Optional[str]]:
    """turno_on for many (aluno_id, date) pairs at once."""
    pairs = set(pairs)
    matriculas = load_matriculas(session, (aluno_id for aluno_id, _ in pairs))
    return {
        (aluno_id, when): turno_on(matriculas.get(aluno_id, []), when)
        for aluno_id, when in pairs
    }
