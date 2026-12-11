"""Mapping smoke tests: one connected row per table, relationships resolve."""
from datetime import date

from db.models import (
    STATUS_ACERTO,
    Aluno,
    Avaliacao,
    Matricula,
    Questao,
    Resposta,
    Resultado,
    Usuario,
)
from db.tests.factories import make_aluno


def _seed(session):
    aluno = make_aluno(session, "Giovanna Victória", "2026001", turno="Vespertino")
    avaliacao = Avaliacao(nome="Simulado 1", tipo="simulado", data_aplicacao=date(2026, 3, 1))
    questao = Questao(avaliacao=avaliacao, numero=1, gabarito="E", disciplina="Matemática")
    resultado = Resultado(aluno=aluno, avaliacao=avaliacao, nota=1, status="corrigido")
    resposta = Resposta(resultado=resultado, questao=questao, alternativa="E", status=STATUS_ACERTO)
    session.add(resposta)
    session.commit()
    return resposta


def test_insert_and_read_every_table(session):
    _seed(session)
    for model in (Usuario, Aluno, Matricula, Avaliacao, Questao, Resultado, Resposta):
        assert session.query(model).count() == 1, model.__tablename__


def test_relationships_resolve_end_to_end(session):
    resposta = _seed(session)

    assert resposta.questao.gabarito == "E"
    assert resposta.questao.avaliacao.nome == "Simulado 1"
    assert resposta.resultado.aluno.nome == "Giovanna Victória"
    assert resposta.resultado.aluno.matriculas[0].turno == "Vespertino"
    assert resposta.resultado.avaliacao.resultados[0].nota == 1
    # New rows get a UUID and the database fills criado_em
    assert resposta.id is not None
    assert resposta.criado_em is not None


def test_student_name_falls_back_to_the_ra(session):
    sem_usuario = Aluno(ra="2026999")
    session.add(sem_usuario)
    session.flush()
    assert sem_usuario.nome == "2026999"
    assert Aluno().nome == "Aluno sem nome"
