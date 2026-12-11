"""Lists the dashboard uses to fill its filters."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api import schemas
from api.deps import get_db
from db import repositories as repo

router = APIRouter()


@router.get("/classes", response_model=List[schemas.ClassOut])
def list_classes(db: Session = Depends(get_db)):
    """The turnos of the students with results (the dashboard's "Turma")."""
    return [schemas.ClassOut(id=turno, name=turno, turno=turno) for turno in repo.list_classes(db)]


@router.get("/students", response_model=List[schemas.StudentOut])
def list_students(
    class_id: Optional[str] = Query(default=None, description="Um turno, ex.: Noturno"),
    db: Session = Depends(get_db),
):
    """Students with results, optionally only those of one turno."""
    return [schemas.StudentOut(**student) for student in repo.list_students(db, class_id=class_id)]


@router.get("/subjects", response_model=List[schemas.SubjectOut])
def list_subjects(db: Session = Depends(get_db)):
    """The áreas (disciplinas) of the stored questions."""
    return [schemas.SubjectOut(id=name, name=name) for name in repo.list_subjects(db)]
