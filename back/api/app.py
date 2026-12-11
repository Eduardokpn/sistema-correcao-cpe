"""FastAPI application: builds the app and includes the routers in api/routers/.

Endpoints:
  GET  /health                         - liveness
  POST /answer-keys/preview            - read a gabarito upload (for the UI preview)
  POST /exams                          - create/get an exam
  GET  /exams                          - list exams
  DELETE /exams/{id}                   - delete an exam and its grading files
  GET  /exams/{id}/answer-key          - the exam's stored gabarito
  PUT  /exams/{id}/answer-key          - change the gabarito and regrade from stored marks
  GET  /classes                        - list the turnos ("Turma" in the dashboard)
  GET  /students                       - list students with results (optional turno filter)
  GET  /subjects                       - list the áreas (questions' disciplinas)
  GET  /results                        - long-format rows (filters: exam/turno/student/área)
  POST /gradings/results-csv           - ingest a ResultsByQuestion.csv + metadata
  POST /gradings                       - grade uploaded images then ingest (needs OMR stack)
  GET  /exams/{id}/results-by-question.csv - raw sheet of the latest image grading
  GET  /exams/{id}/marked-sheets[/{file}]  - sheets with the detected marks drawn on
  GET  /performance/student-subject    - Q1
  GET  /performance/student-exam       - Q2
  GET  /performance/class-exam         - Q3
  GET  /trends/class/{class_id}        - Q4 (overall + per área over time, for a turno)

The data lives in the corujao's atenadados database (see db/database.py).
The grading endpoint that reads images imports the OMR pipeline lazily so the
app (and its tests) load without the OpenCV stack present.
"""
from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.deps import get_db  # noqa: F401 - re-exported: tests override it
from api.routers import exams, gradings, lookups, performance, results


def create_app() -> FastAPI:
    """Build the FastAPI app.

    The tables belong to the corujao, so the app never creates them; the
    database connection only opens on the first request that needs it.
    """
    app = FastAPI(
        title="CPE OMR API",
        version="1.0.0",
        description="Correção de provas OMR e desempenho das turmas.",
    )

    # The UI is the carteirinha_virtual tab, served from another origin (Vercel).
    # Only the origins listed in CPE_CORS_ORIGINS may call the API from a browser.
    origins = cors_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["*"],
        )

    @app.get("/health")
    def health():
        return {"status": "ok"}

    for module in (exams, lookups, results, gradings, performance):
        app.include_router(module.router)
    return app


def cors_origins() -> list[str]:
    """Browser origins allowed to call the API, from CPE_CORS_ORIGINS (comma-separated)."""
    raw = os.environ.get("CPE_CORS_ORIGINS", "")
    return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]


# Default app instance for `uvicorn api.app:app`
app = create_app()


# Default host/port, overridable by env. The project default port is 8001 (8000
# is a common collision with other local services / Docker mappings).
DEFAULT_HOST = os.environ.get("CPE_API_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.environ.get("CPE_API_PORT", "8001"))


def main() -> None:
    """Run the API with the project defaults: `python -m api.app`.

    This is the recommended way to start the backend because it binds to port
    8001 by default. Using the bare `uvicorn api.app:app` CLI instead would fall
    back to uvicorn's own default of 8000.
    """
    import uvicorn

    uvicorn.run(
        "api.app:app",
        host=DEFAULT_HOST,
        port=DEFAULT_PORT,
        reload=os.environ.get("CPE_API_RELOAD", "1") == "1",
    )


if __name__ == "__main__":
    main()
