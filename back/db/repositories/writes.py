"""Writes: everything that changes the database.

`persist_graded_sheet` (what the grading layer calls to store a student's
graded sheet), changing an exam's gabarito and deleting an exam. Every function
takes a Session and flushes; the caller commits.

The atenadados schema has no unique constraints on these tables, so this module
keeps the invariants itself: one exam per name, one question per number within
an exam and one result per student and exam.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session, joinedload

from db.models import (
    RESULTADO_CORRIGIDO,
    STATUS_ACERTO,
    STATUS_EM_BRANCO,
    STATUS_ERRO,
    TIPO_SIMULADO,
    Aluno,
    Avaliacao,
    Questao,
    Resposta,
    Resultado,
)


def today() -> date:
    """Today in São Paulo, the timezone the corujao's database uses."""
    try:
        return datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    except ZoneInfoNotFoundError:  # pragma: no cover - image without tzdata
        return date.today()


# --------------------------------------------------------------------------- #
# Exams and questions
# --------------------------------------------------------------------------- #
def find_exam(session: Session, name: str) -> Optional[Avaliacao]:
    return session.scalars(
        select(Avaliacao).where(Avaliacao.nome == name).order_by(Avaliacao.criado_em).limit(1)
    ).first()


def get_or_create_exam(
    session: Session, name: str, applied_on: Optional[date] = None
) -> Avaliacao:
    exam = find_exam(session, name)
    if exam is None:
        exam = Avaliacao(nome=name, tipo=TIPO_SIMULADO, data_aplicacao=applied_on)
        session.add(exam)
        session.flush()
    elif applied_on and not exam.data_aplicacao:
        exam.data_aplicacao = applied_on
    return exam


def _questions_by_number(session: Session, exam: Avaliacao) -> Dict[int, Questao]:
    questions: Dict[int, Questao] = {}
    for questao in session.scalars(
        select(Questao).where(Questao.id_avaliacao == exam.id).order_by(Questao.criado_em)
    ):
        # The oldest one wins if the table ever got a duplicate number
        if questao.numero is not None:
            questions.setdefault(questao.numero, questao)
    return questions


def _get_or_create_question(
    session: Session,
    exam: Avaliacao,
    questions: Dict[int, Questao],
    number: int,
    correct_answer: Optional[str],
    subject: Optional[str],
) -> Questao:
    questao = questions.get(number)
    if questao is None:
        questao = Questao(
            avaliacao=exam, numero=number, gabarito=correct_answer, disciplina=subject
        )
        session.add(questao)
        questions[number] = questao
        return questao
    # A newer answer key wins, so re-grading with a corrected gabarito replaces
    # the stored one; a run without a key keeps what is there
    if correct_answer and questao.gabarito != correct_answer:
        questao.gabarito = correct_answer
    if subject and not questao.disciplina:
        questao.disciplina = subject
    return questao


# --------------------------------------------------------------------------- #
# Persisting a graded sheet
# --------------------------------------------------------------------------- #
@dataclass
class AnswerInput:
    """One graded question as handed to the repository."""

    number: int
    marked_answer: Optional[str]
    status: str
    correct_answer: Optional[str] = None
    # The question's disciplina, shown as Área
    subject: Optional[str] = None


@dataclass
class SheetInput:
    """A full graded sheet of a student already found in alunos."""

    aluno: Aluno
    exam_name: str
    answers: List[AnswerInput]
    score: Optional[float] = None
    exam_applied_on: Optional[date] = None


def _is_blank(marked_answer: Optional[str]) -> bool:
    return (marked_answer or "").strip() in ("", "-")


def find_result(session: Session, aluno_id, exam_id) -> Optional[Resultado]:
    return session.scalars(
        select(Resultado)
        .where(Resultado.id_aluno == aluno_id, Resultado.id_avaliacao == exam_id)
        .order_by(Resultado.criado_em)
        .limit(1)
    ).first()


def persist_graded_sheet(session: Session, sheet_input: SheetInput) -> Resultado:
    """Write one graded sheet (exam, questions, result, answers) to the DB.

    Re-grading the same student for the same exam replaces the previous
    result's answers rather than duplicating them, so a correction can be re-run
    safely.
    """
    exam = get_or_create_exam(
        session, sheet_input.exam_name, applied_on=sheet_input.exam_applied_on
    )

    resultado = find_result(session, sheet_input.aluno.id, exam.id)
    if resultado is None:
        resultado = Resultado(aluno=sheet_input.aluno, avaliacao=exam)
        session.add(resultado)
    else:
        session.execute(delete(Resposta).where(Resposta.id_resultado == resultado.id))
        session.expire(resultado, ["respostas"])

    questions = _questions_by_number(session, exam)
    acertos = 0
    for answer in sheet_input.answers:
        questao = _get_or_create_question(
            session,
            exam,
            questions,
            number=answer.number,
            correct_answer=answer.correct_answer,
            subject=answer.subject,
        )
        session.add(
            Resposta(
                resultado=resultado,
                questao=questao,
                alternativa=None if _is_blank(answer.marked_answer) else answer.marked_answer.strip(),
                status=answer.status,
            )
        )
        acertos += answer.status == STATUS_ACERTO

    # nota is an integer column: the pipeline's score is the number of acertos
    # (1/0/0 marking); without one, count them
    resultado.nota = round(sheet_input.score) if sheet_input.score is not None else acertos
    resultado.status = RESULTADO_CORRIGIDO
    resultado.data_correcao = today()
    exam.quantidade_questoes = max(exam.quantidade_questoes or 0, len(questions))

    session.flush()
    return resultado


# --------------------------------------------------------------------------- #
# Changing an exam's answer key
# --------------------------------------------------------------------------- #
class AnswerKeyError(ValueError):
    """The requested answer-key change cannot be applied."""


@dataclass
class AnswerKeyUpdate:
    """What changing an exam's gabarito touched."""

    questions_changed: int = 0
    answers_regraded: int = 0
    sheets_rescored: int = 0


def update_answer_key(
    session: Session, exam_id, new_answers: Dict[int, str]
) -> AnswerKeyUpdate:
    """Change the gabarito of some questions and regrade from the stored marks.

    `new_answers` maps question number -> new correct answer; questions left
    out keep their key. Each stored answer to a changed question gets its
    status recomputed by comparing the mark the student made with the new key,
    so no image is read again. Each result's nota moves by the number of
    answers that became (or stopped being) correct, matching the 1/0/0 marking
    the pipeline grades with.

    Only single-answer keys are supported: the comparison does not reproduce
    the engine's multiple-correct / weighted matching.
    """
    cleaned = {}
    for number, answer in new_answers.items():
        answer = (answer or "").strip()
        if not answer:
            raise AnswerKeyError(f"A questão {number} está sem gabarito.")
        if answer[0] in "[(" or "," in answer:
            raise AnswerKeyError(
                f"Questão {number}: gabaritos com mais de uma resposta ou com "
                "pesos precisam de uma nova correção das folhas."
            )
        cleaned[int(number)] = answer

    questions = {}
    for questao in session.scalars(
        select(Questao)
        .where(Questao.id_avaliacao == exam_id, Questao.numero.in_(cleaned))
        .options(joinedload(Questao.respostas).joinedload(Resposta.resultado))
        .order_by(Questao.criado_em)
    ).unique():
        questions.setdefault(questao.numero, questao)
    missing = sorted(set(cleaned) - set(questions))
    if missing:
        raise AnswerKeyError(
            "O simulado não tem as questões: "
            + ", ".join(str(number) for number in missing)
        )

    summary = AnswerKeyUpdate()
    rescored = set()
    for number, new_answer in cleaned.items():
        questao = questions[number]
        if questao.gabarito == new_answer:
            continue
        questao.gabarito = new_answer
        summary.questions_changed += 1

        for resposta in questao.respostas:
            if resposta.resultado is None:
                continue
            if _is_blank(resposta.alternativa):
                status = STATUS_EM_BRANCO
            elif resposta.alternativa.strip().casefold() == new_answer.casefold():
                status = STATUS_ACERTO
            else:
                status = STATUS_ERRO
            if status == resposta.status:
                continue
            delta = (status == STATUS_ACERTO) - (resposta.status == STATUS_ACERTO)
            resposta.status = status
            summary.answers_regraded += 1
            if delta and resposta.resultado.nota is not None:
                resposta.resultado.nota += delta
                rescored.add(resposta.id_resultado)

    summary.sheets_rescored = len(rescored)
    session.flush()
    return summary


# --------------------------------------------------------------------------- #
# Deleting
# --------------------------------------------------------------------------- #
def delete_exam(session: Session, exam_id) -> bool:
    """Delete an exam with its questions, results and answers.

    The foreign keys only set these links to NULL, so the rows are deleted
    here explicitly. Students stay: they belong to the school, not the exam.
    Returns False when the exam does not exist.
    """
    exam = session.get(Avaliacao, exam_id)
    if exam is None:
        return False
    resultados = select(Resultado.id).where(Resultado.id_avaliacao == exam_id)
    questoes = select(Questao.id).where(Questao.id_avaliacao == exam_id)
    session.execute(
        delete(Resposta).where(
            or_(Resposta.id_resultado.in_(resultados), Resposta.id_questao.in_(questoes))
        )
    )
    session.execute(delete(Resultado).where(Resultado.id_avaliacao == exam_id))
    session.execute(delete(Questao).where(Questao.id_avaliacao == exam_id))
    session.delete(exam)
    session.flush()
    return True
