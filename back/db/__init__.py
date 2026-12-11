"""Data-access package for the CPE OMR system.

Holds the SQLAlchemy mappings of the atenadados tables (the corujao's
database), the engine/session factory and the repository layer the FastAPI
service imports. Kept free of any OMR or web concern.
"""
from db.database import (
    DATABASE_URL_ENV,
    get_engine,
    get_session,
    init_db,
    session_scope,
)
from db.models import (
    STATUS_ACERTO,
    STATUS_EM_BRANCO,
    STATUS_ERRO,
    Aluno,
    Avaliacao,
    Base,
    Matricula,
    Questao,
    Resposta,
    Resultado,
    Usuario,
)

__all__ = [
    "DATABASE_URL_ENV",
    "get_engine",
    "get_session",
    "init_db",
    "session_scope",
    "STATUS_ACERTO",
    "STATUS_EM_BRANCO",
    "STATUS_ERRO",
    "Aluno",
    "Avaliacao",
    "Base",
    "Matricula",
    "Questao",
    "Resposta",
    "Resultado",
    "Usuario",
]
