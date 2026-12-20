import importlib
import sys
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

TOKEN = "t" * 32
ROOT = Path(__file__).parent.parent


def test_the_configured_entrypoint_starts_and_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    module, name = config["tool"]["vercel"]["entrypoint"].split(":")
    monkeypatch.setenv("AGENT_TOKEN", TOKEN)
    monkeypatch.syspath_prepend(str(ROOT))
    sys.modules.pop(module, None)

    with TestClient(getattr(importlib.import_module(module), name)) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.post("/chat", json={}).status_code == 401
