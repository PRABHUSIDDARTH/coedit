"""Loading the key-using scripts in tests, with a canary in place of a key. Loading a script
runs nothing."""

import importlib.util
from pathlib import Path

SCRIPTS = ("rag_smoke_real", "rag_eval_real")
_DIRECTORY = Path(__file__).resolve().parents[2] / "scripts"
CANARY = "sk-canary-" + "Z9" * 20  # fake-secret-ok
_loaded: dict = {}


def load(name: str):
    if name not in _loaded:
        spec = importlib.util.spec_from_file_location(name, _DIRECTORY / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _loaded[name] = module
    return _loaded[name]


def set_environment(monkeypatch, tmp_path, module) -> None:
    """The variables the script needs, with the canary as its key."""
    prefix = "RAG_SMOKE" if module.__name__ == "rag_smoke_real" else "RAG_EVAL"
    monkeypatch.setenv(f"{prefix}_API_KEY", CANARY)
    monkeypatch.setenv(f"{prefix}_PROVIDER", "anthropic")
    database = "x_smoke" if prefix == "RAG_SMOKE" else "x_eval"
    monkeypatch.setenv(f"{prefix}_DATABASE_URL", f"postgresql+asyncpg://u:p@127.0.0.1:1/{database}")
    monkeypatch.setenv("RAG_EMBED_DIR", str(tmp_path))
    monkeypatch.setattr(module, "quieten", lambda: None)  # tests keep their own logging
