"""Ingest a parsed ResultsByQuestion sheet into the database.

Bridges the grading output to db.repositories: each student column of the
ResultsByQuestion sheet is matched to a student already in `alunos` (by RA or
name, typed in the UI or taken from the file name) and stored as a result with
one answer per question, carrying the gabarito and the área (disciplina).

A sheet whose student cannot be found is not stored; it comes back as a
warning so the teacher can fix the RA and send it again.

The parsed Resultado label (Acerto/Erro/Não Respondeu) maps to the stored
status (acerto/erro/em_branco).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from sqlalchemy.orm import Session

from db.models import STATUS_ACERTO, STATUS_EM_BRANCO, STATUS_ERRO, Resultado
from db.repositories import AlunoIndex, AnswerInput, SheetInput, persist_graded_sheet
from grading.results import (
    ACERTO,
    ANSWER_KEY_HINTS,
    ERRO,
    NAO_RESPONDEU,
    QUESTION_COLUMN,
    guess_meta_columns,
    load_results_by_question,
    parse_verdict,
    question_number,
    split_scores,
    student_columns,
)

RESULTADO_TO_STATUS = {
    ACERTO: STATUS_ACERTO,
    ERRO: STATUS_ERRO,
    NAO_RESPONDEU: STATUS_EM_BRANCO,
}

# Meta-column name hints, matched case-insensitively by substring. The subárea
# column is only recognised so that it is not taken for the área (the
# database has nowhere to keep it).
AREA_HINTS = ("área", "area", "disciplina")
SUBAREA_HINTS = ("subárea", "subarea", "sub-área", "sub-area", "sub área", "assunto")


@dataclass
class SheetMetadata:
    """Metadata not present in the results sheet, supplied per correction run."""

    exam_name: str
    exam_applied_on: Optional[date] = None
    # Map each sheet column (file name) to the student's RA or name;
    # missing -> taken from the file name
    students: Optional[Dict[str, str]] = None


@dataclass
class IngestOutcome:
    """What an ingest stored, and the sheets it could not."""

    resultados: List[Resultado] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    # Sheet column (file name) each stored result came from, in order
    sheets: List[str] = field(default_factory=list)
    # Sheets read but not stored: student not found, or a second sheet of one
    skipped: int = 0

    @property
    def students(self) -> List[str]:
        return [resultado.aluno.nome for resultado in self.resultados]


def sheet_identifier(file_name: str) -> str:
    """The RA or name a sheet's file name carries: '202601001.jpg' -> '202601001'."""
    return " ".join(re.sub(r"[_\-]+", " ", Path(str(file_name)).stem).split())


def _pick_meta_column(meta_columns, hints, exclude=()):
    for hint in hints:
        for column in meta_columns:
            if column in exclude:
                continue
            if hint in str(column).strip().lower():
                return column
    return None


def ingest_results_by_question(
    session: Session,
    results_by_question: pd.DataFrame,
    metadata: SheetMetadata,
) -> IngestOutcome:
    """Persist every student column of a parsed results sheet."""
    scores, results = split_scores(results_by_question)
    meta_columns = guess_meta_columns(results, scores)
    sheet_cols = student_columns(results, meta_columns)

    # 'Subárea' contains 'área': find it first so the área pick can skip it
    subarea_column = _pick_meta_column(meta_columns, SUBAREA_HINTS)
    area_column = _pick_meta_column(
        meta_columns, AREA_HINTS, exclude={subarea_column} if subarea_column else ()
    )
    answer_key_column = _pick_meta_column(
        meta_columns,
        ANSWER_KEY_HINTS,
        exclude={c for c in (area_column, subarea_column) if c},
    )

    index = AlunoIndex(session)
    given = metadata.students or {}
    outcome = IngestOutcome()
    sheet_of_student: Dict[object, str] = {}
    for column in sheet_cols:
        identifier = (given.get(column) or "").strip() or sheet_identifier(column)
        match = index.find(identifier)
        if match.aluno is None:
            outcome.warnings.append(f"{column}: {match.error}. A folha não foi salva.")
            outcome.skipped += 1
            continue

        previous = sheet_of_student.get(match.aluno.id)
        if previous is not None:
            outcome.warnings.append(
                f"{previous} e {column} são do mesmo aluno ({match.aluno.nome}); "
                f"ficou só a de {column}."
            )
            kept = [
                (resultado, sheet)
                for resultado, sheet in zip(outcome.resultados, outcome.sheets)
                if sheet != previous
            ]
            outcome.resultados = [resultado for resultado, _ in kept]
            outcome.sheets = [sheet for _, sheet in kept]
            outcome.skipped += 1
        sheet_of_student[match.aluno.id] = column

        sheet_input = SheetInput(
            aluno=match.aluno,
            exam_name=metadata.exam_name,
            score=scores.get(column),
            exam_applied_on=metadata.exam_applied_on,
            answers=_build_answers(results, column, area_column, answer_key_column),
        )
        outcome.resultados.append(persist_graded_sheet(session, sheet_input))
        outcome.sheets.append(column)

    return outcome


def _build_answers(results, column, area_column, answer_key_column) -> List[AnswerInput]:
    answers = []
    for position, row in results.iterrows():
        number = question_number(row[QUESTION_COLUMN])
        if number is None:
            # Keep a stable ordering for non-numeric labels
            number = position + 1
        resultado, marked = parse_verdict(row[column])
        answers.append(
            AnswerInput(
                number=number,
                marked_answer=marked,
                status=RESULTADO_TO_STATUS.get(resultado, STATUS_EM_BRANCO),
                correct_answer=_clean(row.get(answer_key_column)) if answer_key_column else None,
                subject=_clean(row.get(area_column)) if area_column else None,
            )
        )
    return answers


def _clean(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def ingest_results_csv(session: Session, path_or_buffer, metadata: SheetMetadata) -> IngestOutcome:
    """Load a ResultsByQuestion csv from disk/buffer and persist it."""
    results = load_results_by_question(path_or_buffer)
    return ingest_results_by_question(session, results, metadata)
