"""Reuse the data package's in-memory DB fixtures for grading tests."""
from db.tests.conftest import engine, session  # noqa: F401 - pytest fixtures
