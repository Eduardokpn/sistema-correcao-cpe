"""Repository layer: persistence and reads over the atenadados tables.

Split by what the code does, and re-exported here so callers keep writing
`from db import repositories as repo` / `from db.repositories import ...`:

- alunos.py:  finding a sheet's student by RA or name, and their turno
- writes.py:  persist_graded_sheet, update_answer_key, delete_exam
- queries.py: the long-format rows the dashboard consumes, list/get lookups
- stats.py:   performance summaries and the turno trend over time

Every function accepts a Session, so callers control the transaction.
"""
from db.repositories.alunos import AlunoIndex, AlunoMatch, normalize_name, turno_label, turno_on
from db.repositories.queries import (
    ACERTO,
    ERRO,
    LONG_FORMAT_COLUMNS,
    NAO_RESPONDEU,
    NOT_INFORMED,
    STATUS_TO_RESULTADO,
    get_exam,
    list_classes,
    list_exams,
    list_questions,
    list_students,
    list_subjects,
    long_format_dataframe,
    long_format_rows,
)
from db.repositories.stats import (
    PerformanceSummary,
    TrendPoint,
    class_improvement_over_time,
    class_performance_in_exam,
    student_performance_in_exam,
    student_performance_in_subject,
)
from db.repositories.writes import (
    AnswerInput,
    AnswerKeyError,
    AnswerKeyUpdate,
    SheetInput,
    delete_exam,
    find_exam,
    get_or_create_exam,
    persist_graded_sheet,
    update_answer_key,
)

__all__ = [
    "AlunoIndex",
    "AlunoMatch",
    "normalize_name",
    "turno_label",
    "turno_on",
    "ACERTO",
    "ERRO",
    "LONG_FORMAT_COLUMNS",
    "NAO_RESPONDEU",
    "NOT_INFORMED",
    "STATUS_TO_RESULTADO",
    "get_exam",
    "list_classes",
    "list_exams",
    "list_questions",
    "list_students",
    "list_subjects",
    "long_format_dataframe",
    "long_format_rows",
    "PerformanceSummary",
    "TrendPoint",
    "class_improvement_over_time",
    "class_performance_in_exam",
    "student_performance_in_exam",
    "student_performance_in_subject",
    "AnswerInput",
    "AnswerKeyError",
    "AnswerKeyUpdate",
    "SheetInput",
    "delete_exam",
    "find_exam",
    "get_or_create_exam",
    "persist_graded_sheet",
    "update_answer_key",
]
