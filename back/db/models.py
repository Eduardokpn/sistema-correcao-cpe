"""SQLAlchemy mappings of the atenadados tables the correction system uses.

The schema belongs to the corujao project (corujao/docker/postgres/002-schema.sql):
this module only maps the existing tables, it never creates them in production.
The app user (atenadados_app) can read and write rows but cannot change the
schema, so there are no migrations here.

    usuarios    <- the student's name (nome)
    alunos      <- the student (ra, identidade); results point here
    matriculas  <- the student's turno, used as the "Turma" of the dashboard
    avaliacoes  <- an exam / simulado
    questoes    <- one question with its gabarito and disciplina (the "Área")
    resultados  <- one graded sheet: a student's submission for an exam
    respostas   <- one question's outcome on a sheet

The schema has no subárea, exam sequence or unique constraints for these
tables: the repositories keep one question per number and one result per
student and exam themselves.

`Base.metadata.create_all` still works (tests run it on SQLite, where the
`atenadados` schema is translated away, see db.database).
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

SCHEMA = "atenadados"

# Stored in respostas.status. The schema leaves the column free; these are the
# values this system writes (and the only ones it reads back).
STATUS_ACERTO = "acerto"
STATUS_ERRO = "erro"
STATUS_EM_BRANCO = "em_branco"
STATUSES = (STATUS_ACERTO, STATUS_ERRO, STATUS_EM_BRANCO)

# resultados.status of a graded sheet and avaliacoes.tipo of a simulado
RESULTADO_CORRIGIDO = "corrigido"
TIPO_SIMULADO = "simulado"


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA)


def _id() -> Mapped[uuid.UUID]:
    # The database defaults to gen_random_uuid(); generating it here instead
    # lets new rows be linked before a flush (and works on SQLite in tests)
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


def _criado_em() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Usuario(Base):
    __tablename__ = "usuarios"

    id: Mapped[uuid.UUID] = _id()
    criado_em: Mapped[datetime] = _criado_em()
    nupe: Mapped[Optional[str]] = mapped_column(Text)
    nome: Mapped[Optional[str]] = mapped_column(Text)
    email: Mapped[Optional[str]] = mapped_column(Text, unique=True)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Aluno(Base):
    __tablename__ = "alunos"

    id: Mapped[uuid.UUID] = _id()
    criado_em: Mapped[datetime] = _criado_em()
    id_usuario: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("usuarios.id", ondelete="SET NULL"), unique=True
    )
    identidade: Mapped[Optional[str]] = mapped_column(Text, unique=True)
    ra: Mapped[Optional[str]] = mapped_column(Text, unique=True)

    usuario: Mapped[Optional[Usuario]] = relationship()
    matriculas: Mapped[List["Matricula"]] = relationship(back_populates="aluno")

    @property
    def nome(self) -> str:
        """The name to show: the user's name, else the RA."""
        if self.usuario is not None and (self.usuario.nome or "").strip():
            return self.usuario.nome.strip()
        return self.ra or "Aluno sem nome"


class Matricula(Base):
    __tablename__ = "matriculas"

    id: Mapped[uuid.UUID] = _id()
    criado_em: Mapped[datetime] = _criado_em()
    id_aluno: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("alunos.id", ondelete="SET NULL")
    )
    turno: Mapped[Optional[str]] = mapped_column(Text)
    data_ingresso: Mapped[Optional[date]] = mapped_column(Date)
    data_conclusao: Mapped[Optional[date]] = mapped_column(Date)
    data_evasao: Mapped[Optional[date]] = mapped_column(Date)
    motivo_evasao: Mapped[Optional[str]] = mapped_column(Text)

    aluno: Mapped[Optional[Aluno]] = relationship(back_populates="matriculas")


class Avaliacao(Base):
    """An exam / simulado."""

    __tablename__ = "avaliacoes"

    id: Mapped[uuid.UUID] = _id()
    criado_em: Mapped[datetime] = _criado_em()
    nome: Mapped[Optional[str]] = mapped_column(Text)
    tipo: Mapped[Optional[str]] = mapped_column(Text)
    data_aplicacao: Mapped[Optional[date]] = mapped_column(Date)
    quantidade_questoes: Mapped[Optional[int]] = mapped_column(Integer)

    questoes: Mapped[List["Questao"]] = relationship(back_populates="avaliacao")
    resultados: Mapped[List["Resultado"]] = relationship(back_populates="avaliacao")


class Questao(Base):
    """One question of an exam with its gabarito; disciplina is the dashboard's Área."""

    __tablename__ = "questoes"

    id: Mapped[uuid.UUID] = _id()
    criado_em: Mapped[datetime] = _criado_em()
    id_avaliacao: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("avaliacoes.id", ondelete="SET NULL")
    )
    numero: Mapped[Optional[int]] = mapped_column(Integer)
    disciplina: Mapped[Optional[str]] = mapped_column(Text)
    gabarito: Mapped[Optional[str]] = mapped_column(Text)
    anulada: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    avaliacao: Mapped[Optional[Avaliacao]] = relationship(back_populates="questoes")
    respostas: Mapped[List["Resposta"]] = relationship(back_populates="questao")


class Resultado(Base):
    """One graded sheet: a student's submission for an exam. nota = number of acertos."""

    __tablename__ = "resultados"

    id: Mapped[uuid.UUID] = _id()
    criado_em: Mapped[datetime] = _criado_em()
    id_aluno: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("alunos.id", ondelete="SET NULL")
    )
    id_avaliacao: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("avaliacoes.id", ondelete="SET NULL")
    )
    status: Mapped[Optional[str]] = mapped_column(Text)
    data_correcao: Mapped[Optional[date]] = mapped_column(Date)
    nota: Mapped[Optional[int]] = mapped_column(Integer)

    aluno: Mapped[Optional[Aluno]] = relationship()
    avaliacao: Mapped[Optional[Avaliacao]] = relationship(back_populates="resultados")
    respostas: Mapped[List["Resposta"]] = relationship(back_populates="resultado")


class Resposta(Base):
    """One question's outcome on a sheet: the marked alternativa and its status."""

    __tablename__ = "respostas"

    id: Mapped[uuid.UUID] = _id()
    criado_em: Mapped[datetime] = _criado_em()
    id_resultado: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("resultados.id", ondelete="SET NULL")
    )
    id_questao: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("questoes.id", ondelete="SET NULL")
    )
    alternativa: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[Optional[str]] = mapped_column(Text)

    resultado: Mapped[Optional[Resultado]] = relationship(back_populates="respostas")
    questao: Mapped[Optional[Questao]] = relationship(back_populates="respostas")
