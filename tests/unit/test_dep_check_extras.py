"""The startup dependency check must look up "pkg[extra]" requirements by the package name.

Phase 2 added "uvicorn[standard]" to requirements.txt; looking that string up as a
distribution failed, so every gunicorn worker in the container exited at startup (code 8).
"""
import importlib.metadata

from cps import dep_check


def test_extras_are_stripped_before_lookup(tmp_path, monkeypatch):
    (tmp_path / "requirements.txt").write_text("pytest[testing]>=1.0,<1000\n")
    monkeypatch.setattr(dep_check, "BASE_DIR", str(tmp_path))
    deps = dep_check.load_dependencies()
    assert deps[0][1] == "pytest"
    assert deps[0][0] == importlib.metadata.version("pytest")

