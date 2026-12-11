"""Endpoint tests against an in-memory SQLite DB via FastAPI TestClient.

Seeds data through the /gradings/results-csv ingest endpoint (no OMR stack
needed) and then exercises the read + teacher-question endpoints. The client
fixture already has two students, Giovanna (RA 2026001) and Pedro (RA 2026002),
both in the Noturno.
"""
import io
import json
import uuid

RESULTS_CSV = """question,Área,Subárea,Gabarito,giovanna.png,pedro.png
score,,,,2.0,1.0
q1,Matemática,Álgebra,E,correct-E,incorrect-C
q2,Linguagem e Códigos,Português,B,correct-B,unmarked
q3,Matemática,Geometria,A,unmarked,correct-A
"""


def _ingest(client, exam_name="Simulado 1", applied_on="2026-03-01", students=None):
    return client.post(
        "/gradings/results-csv",
        data={
            "exam_name": exam_name,
            "applied_on": applied_on,
            # giovanna.png is matched by its file name; pedro.png by the RA
            "students": json.dumps(students if students is not None else {"pedro.png": "2026002"}),
        },
        files={"results_csv": ("ResultsByQuestion.csv", io.BytesIO(RESULTS_CSV.encode()), "text/csv")},
    )


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_ingest_and_list_exams(client):
    response = _ingest(client)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["sheets_ingested"] == 2
    assert set(body["students"]) == {"Giovanna", "Pedro"}
    assert body["warnings"] == []

    exams = client.get("/exams").json()
    assert len(exams) == 1
    assert exams[0]["id"] == body["exam_id"]
    assert exams[0]["name"] == "Simulado 1"
    assert exams[0]["applied_on"] == "2026-03-01"
    assert exams[0]["question_count"] == 3


def test_results_shape_and_filters(client):
    _ingest(client)

    results = client.get("/results").json()
    # Canonical long-format columns are advertised
    assert results["columns"] == [
        "Nome do Aluno",
        "Turma",
        "Área",
        "Número da questão",
        "Questão",
        "Resposta do aluno",
        "Resultado",
    ]
    # 2 students x 3 questions, Turma = the turno of the enrolment
    assert len(results["rows"]) == 6
    assert {row["Turma"] for row in results["rows"]} == {"Noturno"}
    assert {row["RA"] for row in results["rows"]} == {"2026001", "2026002"}

    # Filter by área: Matemática has q1 + q3 -> 2 per student = 4 rows
    subjects = {s["name"]: s["id"] for s in client.get("/subjects").json()}
    assert set(subjects) == {"Matemática", "Linguagem e Códigos"}
    mat_rows = client.get("/results", params={"subject_id": subjects["Matemática"]}).json()["rows"]
    assert len(mat_rows) == 4
    assert all(row["Área"] == "Matemática" for row in mat_rows)


def test_unknown_student_is_reported_and_not_saved(client):
    response = _ingest(client, students={"pedro.png": "9999999"})
    assert response.status_code == 200
    body = response.json()
    assert body["students"] == ["Giovanna"]
    assert (body["sheets_ingested"], body["sheets_skipped"]) == (1, 1)
    assert body["warnings"] == [
        "pedro.png: nenhum aluno com o RA ou nome “9999999”. A folha não foi salva."
    ]


def test_nothing_saved_when_no_student_is_found(client):
    response = _ingest(client, students={"giovanna.png": "x", "pedro.png": "y"})
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Nenhuma folha foi salva.")
    assert client.get("/exams").json() == []


def test_create_exam_endpoint(client):
    response = client.post("/exams", json={"name": "Simulado 2", "applied_on": "2026-05-01"})
    assert response.status_code == 200
    assert response.json()["name"] == "Simulado 2"
    # Same name, same exam
    assert client.post("/exams", json={"name": "Simulado 2"}).json()["id"] == response.json()["id"]


def test_lookups(client):
    _ingest(client)
    assert client.get("/classes").json() == [{"id": "Noturno", "name": "Noturno", "turno": "Noturno"}]
    students = client.get("/students", params={"class_id": "noturno"}).json()
    assert [(s["name"], s["ra"], s["turno"]) for s in students] == [
        ("Giovanna", "2026001", "Noturno"),
        ("Pedro", "2026002", "Noturno"),
    ]
    assert client.get("/students", params={"class_id": "Vespertino"}).json() == []


def test_student_subject_performance(client):
    _ingest(client)
    students = {s["name"]: s["id"] for s in client.get("/students").json()}

    # Giovanna in Matemática: q1 correct, q3 unmarked -> 1/2 = 50%
    body = client.get(
        "/performance/student-subject",
        params={"student_id": students["Giovanna"], "subject_id": "Matemática"},
    ).json()
    assert body["total"] == 2
    assert body["acertos"] == 1
    assert body["taxa_acerto"] == 50.0


def test_student_exam_performance(client):
    _ingest(client)
    students = {s["name"]: s["id"] for s in client.get("/students").json()}
    exams = client.get("/exams").json()

    # Giovanna: q1 correct, q2 correct, q3 unmarked -> 2/3
    body = client.get(
        "/performance/student-exam",
        params={"student_id": students["Giovanna"], "exam_id": exams[0]["id"]},
    ).json()
    assert body["total"] == 3
    assert body["acertos"] == 2
    assert body["em_branco"] == 1


def test_class_exam_performance(client):
    _ingest(client)
    exams = client.get("/exams").json()

    # Noturno, exam 1: 6 answers total, 3 acertos (Giovanna q1,q2 + Pedro q3)
    body = client.get(
        "/performance/class-exam",
        params={"class_id": "Noturno", "exam_id": exams[0]["id"]},
    ).json()
    assert body["total"] == 6
    assert body["acertos"] == 3
    assert body["taxa_acerto"] == 50.0


def test_class_trend_over_two_exams(client):
    _ingest(client, exam_name="Simulado 2", applied_on="2026-05-01")
    _ingest(client, exam_name="Simulado 1", applied_on="2026-03-01")

    trend = client.get("/trends/class/Noturno").json()

    assert trend["class_id"] == "Noturno"
    # Ordered by the date the exams were applied
    assert [p["exam_name"] for p in trend["points"]] == ["Simulado 1", "Simulado 2"]
    assert "Matemática" in trend["points"][0]["by_subject"]
    assert trend["points"][0]["overall"]["total"] == 6


def test_ids_must_be_uuids(client):
    assert client.get("/exams/1/answer-key").status_code == 422
    assert client.get("/results", params={"exam_id": "1"}).status_code == 422


def _grade(client, question_count, key_csv="Questão,Gabarito\nq1,A\nq2,B\n"):
    return client.post(
        "/gradings",
        data={"exam_name": "Simulado 1", "question_count": str(question_count)},
        files=[
            ("images", ("aluno.png", io.BytesIO(b"not an image"), "image/png")),
            ("answer_key", ("gabarito.csv", io.BytesIO(key_csv.encode()), "text/csv")),
        ],
    )


def test_grading_rejects_unknown_question_count(client):
    response = _grade(client, 85)
    assert response.status_code == 422
    assert "72, 80, 90" in response.json()["detail"]


def test_grading_rejects_answer_key_outside_the_sheet(client):
    response = _grade(client, 80, key_csv="Questão,Gabarito\nq1,A\nq85,B\n")
    assert response.status_code == 422
    assert "q85" in response.json()["detail"]
    assert client.get("/exams").json() == []


def test_grading_files_are_served_per_exam(client):
    from grading import artifacts

    exam, other = uuid.uuid4(), uuid.uuid4()
    assert client.get(f"/exams/{exam}/results-by-question.csv").status_code == 404
    assert client.get(f"/exams/{exam}/marked-sheets").json() == []

    artifacts.save(exam, "question,a.png\nq1,correct-A\n", {"a.png": b"\x89PNG fake"})

    response = client.get(f"/exams/{exam}/results-by-question.csv")
    assert response.status_code == 200
    assert "correct-A" in response.text

    assert client.get(f"/exams/{exam}/marked-sheets").json() == ["a.png"]
    assert client.get(f"/exams/{exam}/marked-sheets/a.png").content == b"\x89PNG fake"
    # Only listed files are served - no walking out of the exam's folder
    assert client.get(f"/exams/{exam}/marked-sheets/..%2FResultsByQuestion.csv").status_code == 404
    assert client.get(f"/exams/{other}/marked-sheets/a.png").status_code == 404


def test_image_grading_stores_its_files(client):
    import json as _json

    from grading.sheets import template_and_config_paths
    from grading.tests.test_sheets import OPTIONS, _draw_sheet

    template = _json.loads(template_and_config_paths(80)[0].read_text(encoding="utf-8"))
    labels = [f"q{number}" for number in range(1, 81)]
    key = {label: OPTIONS[index % 5] for index, label in enumerate(labels)}
    key_csv = "Questão,Gabarito\n" + "\n".join(f"{q},{a}" for q, a in key.items())

    response = client.post(
        "/gradings",
        data={
            "exam_name": "Simulado 1",
            "question_count": "80",
            "students": json.dumps({"aluna.png": "2026001"}),
        },
        files=[
            ("images", ("aluna.png", io.BytesIO(_draw_sheet(template, key)), "image/png")),
            ("answer_key", ("gabarito.csv", io.BytesIO(key_csv.encode()), "text/csv")),
        ],
    )
    assert response.status_code == 200, response.text
    exam_id = response.json()["exam_id"]

    assert client.get(f"/exams/{exam_id}/marked-sheets").json() == ["aluna.png"]
    assert client.get(f"/exams/{exam_id}/marked-sheets/aluna.png").content[:4] == b"\x89PNG"
    assert "aluna.png" in client.get(f"/exams/{exam_id}/results-by-question.csv").text


def test_answer_key_endpoint(client):
    exam_id = _ingest(client).json()["exam_id"]

    response = client.get(f"/exams/{exam_id}/answer-key")
    assert response.status_code == 200
    assert response.json() == [
        {"number": 1, "correct_answer": "E", "area": "Matemática"},
        {"number": 2, "correct_answer": "B", "area": "Linguagem e Códigos"},
        {"number": 3, "correct_answer": "A", "area": "Matemática"},
    ]

    assert client.get(f"/exams/{uuid.uuid4()}/answer-key").status_code == 404


def test_changing_the_answer_key_regrades_the_exam(client):
    exam_id = _ingest(client).json()["exam_id"]

    # q1: Giovanna marked E (was right), Pedro marked C (was wrong)
    response = client.put(
        f"/exams/{exam_id}/answer-key",
        json=[{"number": 1, "correct_answer": "C"}, {"number": 2, "correct_answer": "B"}],
    )
    assert response.status_code == 200
    assert response.json() == {
        "questions_changed": 1,
        "answers_regraded": 2,
        "sheets_rescored": 2,
    }

    key = client.get(f"/exams/{exam_id}/answer-key").json()
    assert [item["correct_answer"] for item in key] == ["C", "B", "A"]

    rows = client.get("/results", params={"exam_id": exam_id}).json()["rows"]
    q1 = {
        row["Nome do Aluno"]: row["Resultado"]
        for row in rows
        if row["Número da questão"] == 1
    }
    assert q1 == {"Giovanna": "Erro", "Pedro": "Acerto"}
    # Blank answers stay blank whatever the key says
    q2 = {
        row["Nome do Aluno"]: row["Resultado"]
        for row in rows
        if row["Número da questão"] == 2
    }
    assert q2["Pedro"] == "Não Respondeu"


def test_changing_the_answer_key_moves_the_scores(client):
    from db.models import Resultado

    exam_id = _ingest(client).json()["exam_id"]
    client.put(
        f"/exams/{exam_id}/answer-key", json=[{"number": 1, "correct_answer": "C"}]
    )

    with client.session_factory() as session:
        notas = {r.aluno.nome: r.nota for r in session.query(Resultado).all()}
    # Giovanna 2 -> 1, Pedro 1 -> 2
    assert notas == {"Giovanna": 1, "Pedro": 2}


def test_answer_key_change_is_rejected_whole(client):
    exam_id = _ingest(client).json()["exam_id"]

    for changes in (
        [{"number": 1, "correct_answer": "C"}, {"number": 99, "correct_answer": "A"}],
        [{"number": 1, "correct_answer": "C"}, {"number": 2, "correct_answer": " "}],
        [{"number": 1, "correct_answer": "['A', 'B']"}],
    ):
        response = client.put(f"/exams/{exam_id}/answer-key", json=changes)
        assert response.status_code == 422

    key = client.get(f"/exams/{exam_id}/answer-key").json()
    assert [item["correct_answer"] for item in key] == ["E", "B", "A"]
    assert (
        client.put(f"/exams/{uuid.uuid4()}/answer-key", json=[]).status_code == 404
    )


def test_blank_sheet_is_saved_with_a_warning(client):
    csv_text = (
        "question,Gabarito,2026001.png,2026002.png,sem_aluno.png\n"
        "score,,1.0,0.0,0.0\n"
        "q1,E,correct-E,unmarked,unmarked\n"
        "q2,B,incorrect-A,unmarked,unmarked\n"
    )
    response = client.post(
        "/gradings/results-csv",
        data={"exam_name": "Simulado 1"},
        files={"results_csv": ("r.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["sheets_ingested"] == 2
    # The unsaved sheet is reported once, as not saved, and first
    assert len(body["warnings"]) == 2
    assert body["warnings"][0].startswith("sem_aluno.png: nenhum aluno")
    assert body["warnings"][1].startswith("2026002.png: nenhuma marcação lida")

    assert _ingest(client, exam_name="Simulado 2").json()["warnings"] == []


def test_delete_exam_endpoint(client):
    from grading import artifacts

    exam_id = _ingest(client).json()["exam_id"]
    artifacts.save(exam_id, RESULTS_CSV, {"a.png": b"\x89PNG fake"})

    assert client.delete(f"/exams/{exam_id}").status_code == 204

    assert client.get("/exams").json() == []
    assert client.get(f"/exams/{exam_id}/answer-key").status_code == 404
    assert client.get(f"/exams/{exam_id}/marked-sheets").json() == []
    assert client.get(f"/exams/{exam_id}/results-by-question.csv").status_code == 404
    assert client.get("/results").json()["rows"] == []
    # The students are the school's, not the exam's
    from db.models import Aluno

    with client.session_factory() as session:
        assert session.query(Aluno).count() == 2
    assert client.delete(f"/exams/{exam_id}").status_code == 404


def test_answer_key_change_reaches_the_stored_csv(client):
    from grading import artifacts

    exam_id = _ingest(client).json()["exam_id"]
    stored = (
        '"question","Área","Subárea","Gabarito","giovanna.png","pedro.png"\n'
        '"score","","","",2.0,1.0\n'
        '"q1","Matemática","Álgebra","E","correct-E","incorrect-C"\n'
        '"q2","Linguagem e Códigos","Português","B","correct-B","unmarked"\n'
        '"q3","Matemática","Geometria","A","","correct-A"\n'
    )
    artifacts.save(exam_id, stored, {})

    client.put(
        f"/exams/{exam_id}/answer-key",
        json=[{"number": 1, "correct_answer": "C"}, {"number": 3, "correct_answer": "D"}],
    )

    text = client.get(f"/exams/{exam_id}/results-by-question.csv").text
    assert text == (
        '"question","Área","Subárea","Gabarito","giovanna.png","pedro.png"\n'
        '"score","","","",1.0,1.0\n'
        '"q1","Matemática","Álgebra","C","incorrect-E","correct-C"\n'
        '"q2","Linguagem e Códigos","Português","B","correct-B","unmarked"\n'
        '"q3","Matemática","Geometria","D","","incorrect-A"\n'
    )


# ------------------------------------------------- answer-key preview / CORS
def test_answer_key_preview_reads_csv_with_any_separator(client):
    csv = "Questão;Gabarito;Área\nq1; E ;Matemática\nq2;B;\n".encode("utf-8-sig")
    response = client.post(
        "/answer-keys/preview",
        files={"answer_key": ("gabarito.csv", io.BytesIO(csv), "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["columns"] == ["Questão", "Gabarito", "Área"]
    assert body["rows"] == [
        {"Questão": "q1", "Gabarito": "E", "Área": "Matemática"},
        {"Questão": "q2", "Gabarito": "B", "Área": ""},
    ]


def test_answer_key_preview_reads_xlsx(client):
    import pandas as pd

    buffer = io.BytesIO()
    pd.DataFrame({"Questão": ["q1", "q2"], "Gabarito": ["A", None]}).to_excel(
        buffer, index=False
    )
    response = client.post(
        "/answer-keys/preview",
        files={"answer_key": ("gabarito.xlsx", io.BytesIO(buffer.getvalue()), "application/octet-stream")},
    )
    assert response.status_code == 200
    assert response.json()["rows"] == [
        {"Questão": "q1", "Gabarito": "A"},
        {"Questão": "q2", "Gabarito": ""},
    ]


def test_cors_allows_only_the_configured_origins(monkeypatch):
    from fastapi.testclient import TestClient

    from api.app import create_app

    monkeypatch.setenv(
        "CPE_CORS_ORIGINS", "https://carteirinha.example, http://localhost:5173/"
    )
    test_client = TestClient(create_app())

    allowed = test_client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"

    denied = test_client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in denied.headers

    preflight = test_client.options(
        f"/exams/{uuid.uuid4()}",
        headers={
            "Origin": "https://carteirinha.example",
            "Access-Control-Request-Method": "DELETE",
        },
    )
    assert preflight.status_code == 200


def test_no_cors_without_configured_origins(monkeypatch):
    from fastapi.testclient import TestClient

    from api.app import create_app

    monkeypatch.delenv("CPE_CORS_ORIGINS", raising=False)
    response = TestClient(create_app()).get(
        "/health", headers={"Origin": "http://localhost:5173"}
    )
    assert "access-control-allow-origin" not in response.headers
