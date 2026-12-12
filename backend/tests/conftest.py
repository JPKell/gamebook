import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gamebook.api import create_app
from gamebook.config import Settings


@pytest.fixture(autouse=True)
def _isolate_oidc_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep repo .env OIDC settings loaded by CLI tests from leaking across tests."""
    for key in list(os.environ):
        if key.startswith("GAMEBOOK_OIDC_"):
            monkeypatch.delenv(key, raising=False)
    yield
    for key in list(os.environ):
        if key.startswith("GAMEBOOK_OIDC_"):
            os.environ.pop(key, None)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", cors_origins=["http://testserver"])


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as c:
        yield c
