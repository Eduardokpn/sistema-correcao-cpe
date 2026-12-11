"""API test harness: a TestClient wired to an isolated in-memory database.

Overrides the app's get_db dependency so every test gets a fresh schema (the
atenadados mappings on SQLite) with two students already enrolled, the way the
corujao would have them: Giovanna (RA 2026001) and Pedro (RA 2026002), both in
the Noturno.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from api.app import create_app, get_db
from db.database import get_engine, init_db
from db.tests.factories import make_aluno


@pytest.fixture
def client(tmp_path, monkeypatch):
    # Grading files (raw csv, marked sheets) go to a throwaway folder
    monkeypatch.setenv("CPE_ARTIFACTS_DIR", str(tmp_path / "gradings"))
    # A single shared in-memory engine for the life of one test
    engine = get_engine(url="sqlite:///:memory:")
    init_db(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    with TestingSession() as session:
        make_aluno(session, "Giovanna", "2026001", turno="noturno")
        make_aluno(session, "Pedro", "2026002", turno="Noturno")
        session.commit()

    app = create_app()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        test_client.engine = engine  # exposed for direct seeding if needed
        test_client.session_factory = TestingSession
        yield test_client

    app.dependency_overrides.clear()
    engine.dispose()
