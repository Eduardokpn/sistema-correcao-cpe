"""Grading: read sheet images or ingest a results sheet, and serve the files.

The route that reads images imports the OMR pipeline lazily so the app (and its
tests) load without the OpenCV stack present.
"""
from __future__ import annotations

import io
import json
from datetime import date
from typing import List, Optional
from uuid import UUID

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from api import schemas
from api.deps import get_db
from grading import artifacts
from grading.ingest import SheetMetadata, ingest_results_by_question
from grading.results import blank_sheets, load_results_by_question

router = APIRouter()


@router.post("/answer-keys/preview", response_model=schemas.AnswerKeyPreviewOut)
async def preview_answer_key(answer_key: UploadFile = File(...)):
    """Read a gabarito the same way POST /gradings will, without grading anything.

    The UI uses it to find the question/answer columns and to check the keys
    against the chosen sheet before the upload of the images.
    """
    try:
        frame = _read_answer_key(await answer_key.read(), answer_key.filename)
    except ImportError as error:
        raise HTTPException(
            status_code=503,
            detail=f"Não foi possível ler a planilha Excel: dependência ausente no servidor ({error}).",
        )
    except Exception as error:
        raise HTTPException(
            status_code=400, detail=f"Planilha do gabarito inválida: {error}"
        )
    frame.columns = [str(column).strip() for column in frame.columns]
    frame = frame.fillna("").astype(str).apply(lambda column: column.str.strip())
    return schemas.AnswerKeyPreviewOut(
        columns=list(frame.columns), rows=frame.to_dict(orient="records")
    )


@router.post("/gradings/results-csv", response_model=schemas.GradingResultOut)
async def ingest_results_csv_endpoint(
    results_csv: UploadFile = File(...),
    exam_name: str = Form(...),
    applied_on: Optional[date] = Form(default=None),
    students: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
):
    """Ingest an already-graded ResultsByQuestion.csv.

    `students` is a JSON object mapping each sheet column (file name) to the
    student's RA or name; a sheet left out is matched by its file name.
    """
    raw = await results_csv.read()
    try:
        results = load_results_by_question(io.BytesIO(raw))
    except Exception as error:
        raise HTTPException(status_code=400, detail=f"CSV inválido: {error}")

    outcome = _ingest(db, results, exam_name, applied_on, students)
    return _grading_result(outcome, warnings=_blank_sheet_warnings(results, outcome.sheets))


@router.post("/gradings", response_model=schemas.GradingResultOut)
async def grade_images_endpoint(
    images: List[UploadFile] = File(...),
    answer_key: UploadFile = File(...),
    exam_name: str = Form(...),
    applied_on: Optional[date] = Form(default=None),
    students: Optional[str] = Form(default=None),
    question_count: Optional[int] = Form(default=None),
    db: Session = Depends(get_db),
):
    """Grade uploaded sheet images with the OMR pipeline, then ingest.

    `question_count` (72, 80 or 90) selects the CPE sheet template; omitted,
    the default sheet (80) is used. `students` works as in /gradings/results-csv.

    Imports the OMR pipeline lazily so the API loads without the OpenCV
    stack; a missing dependency surfaces as a clear 503 instead of an
    import-time crash.
    """
    try:
        from grading.bridge import grade
    except Exception as error:  # pragma: no cover - env-dependent
        raise HTTPException(
            status_code=503,
            detail=f"Pipeline de correção indisponível: {error}",
        )

    image_payload = [(f.filename, await f.read()) for f in images]
    try:
        answer_key_frame = _read_answer_key(
            await answer_key.read(), answer_key.filename
        )
    except ImportError as error:
        # Missing Excel engine (openpyxl/xlrd). Surface a clear, actionable
        # message instead of an opaque 500.
        raise HTTPException(
            status_code=503,
            detail=(
                "Não foi possível ler a planilha Excel: dependência ausente "
                f"no servidor ({error}). Instale 'openpyxl' ou envie a "
                "planilha em CSV."
            ),
        )
    except Exception as error:
        raise HTTPException(
            status_code=400,
            detail=f"Planilha do gabarito inválida: {error}",
        )
    try:
        # In a worker thread: grading a class takes minutes, and running it
        # here would freeze every other request, the health check included
        graded = await run_in_threadpool(
            grade, image_payload, answer_key_frame, question_count=question_count
        )
    except Exception as error:
        raise HTTPException(status_code=422, detail=str(error))

    outcome = _ingest(db, graded.results, exam_name, applied_on, students, log=graded.log)
    exam_id = outcome.resultados[0].id_avaliacao
    # Best effort: the answers are already saved, so a full disk must not
    # turn a finished correction into an error
    try:
        artifacts.save(exam_id, graded.raw_csv, graded.marked_images)
    except OSError as error:
        graded.log += f"\nWARNING could not store the grading files: {error}"
    return _grading_result(
        outcome,
        log=graded.log,
        warnings=_blank_sheet_warnings(graded.results, outcome.sheets),
    )


def _ingest(db: Session, results, exam_name, applied_on, students, log=None):
    """Store the sheets; fail the request when not one of them found its student."""
    metadata = SheetMetadata(
        exam_name=exam_name.strip(),
        exam_applied_on=applied_on,
        students=_parse_json_map(students),
    )
    outcome = ingest_results_by_question(db, results, metadata)
    if not outcome.resultados:
        db.rollback()
        problems = "\n".join(outcome.warnings) or "Nenhuma folha encontrada na planilha."
        detail = f"Nenhuma folha foi salva.\n{problems}"
        if log:
            detail += f"\n\n{log}"
        raise HTTPException(status_code=422, detail=detail)
    db.commit()
    return outcome


def _grading_result(outcome, log=None, warnings=()) -> schemas.GradingResultOut:
    exam = outcome.resultados[0].avaliacao
    return schemas.GradingResultOut(
        exam_id=exam.id,
        exam_name=exam.nome,
        sheets_ingested=len(outcome.resultados),
        sheets_skipped=outcome.skipped,
        students=outcome.students,
        log=log,
        # The sheets that were not saved come first: they need action
        warnings=[*outcome.warnings, *warnings],
    )


# ------------------------------------------------------- grading files
@router.get("/exams/{exam_id}/results-by-question.csv")
def results_by_question_csv(exam_id: UUID):
    """The raw ResultsByQuestion.csv of the exam's latest image grading."""
    path = artifacts.results_csv_path(exam_id)
    if path is None:
        raise HTTPException(
            status_code=404,
            detail="Este simulado não tem planilha ResultsByQuestion guardada.",
        )
    return FileResponse(path, media_type="text/csv", filename=path.name)

@router.get("/exams/{exam_id}/marked-sheets", response_model=List[str])
def marked_sheets(exam_id: UUID):
    """File names of the exam's sheets with the detected marks drawn on."""
    return artifacts.marked_sheet_names(exam_id)

@router.get("/exams/{exam_id}/marked-sheets/{file_name}")
def marked_sheet(exam_id: UUID, file_name: str):
    path = artifacts.marked_sheet_path(exam_id, file_name)
    if path is None:
        raise HTTPException(status_code=404, detail="Folha não encontrada.")
    return FileResponse(path)


def _blank_sheet_warnings(results: pd.DataFrame, saved_sheets: List[str]) -> List[str]:
    """One message per saved sheet read without a single mark."""
    return [
        f"{sheet}: nenhuma marcação lida. A folha foi salva como em branco; "
        "confira o scan e corrija de novo se o aluno respondeu."
        for sheet in blank_sheets(results)
        if sheet in saved_sheets
    ]


def _parse_json_map(value: Optional[str]) -> Optional[dict]:
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"JSON inválido: {value!r}")
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="Esperado um objeto JSON.")
    return parsed


def _read_answer_key(raw: bytes, file_name: Optional[str]) -> pd.DataFrame:
    suffix = (file_name or "").lower()
    if suffix.endswith((".xlsx", ".xls")):
        return pd.read_excel(io.BytesIO(raw), dtype=str)
    return pd.read_csv(
        io.BytesIO(raw),
        sep=None,
        engine="python",
        encoding="utf-8-sig",
        dtype=str,
        keep_default_na=False,
    )
