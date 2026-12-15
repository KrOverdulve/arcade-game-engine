

def test_frozen_app_uses_a_python_installed_on_the_computer(monkeypatch, tmp_path):
    """As a standalone app, sys.executable is the app itself: games need a real Python."""
    import sys

    from arcade_designer import environment

    environment.system_python.cache_clear()
    monkeypatch.setattr(environment, "FROZEN", True)
    monkeypatch.setenv(environment.PYTHON_VARIABLE, sys.executable)
    found = environment.system_python()
    assert found is not None and environment.base_python() == found == environment.designer_python()
    assert environment.setup_steps(tmp_path)[0][1] == found

    environment.system_python.cache_clear()
    monkeypatch.setattr(environment, "_candidates", lambda: [[str(tmp_path / "missing" / "python3")]])
    assert environment.base_python() is None
    import pytest
    with pytest.raises(RuntimeError, match="python.org"):
        environment.setup_steps(tmp_path)
    environment.system_python.cache_clear()


def test_finds_a_python_on_this_computer():
    from arcade_designer import environment

    environment.system_python.cache_clear()
    found = environment.system_python()
    environment.system_python.cache_clear()
    assert found is None or found.endswith(("python.exe", "python3", "python")) or "python3." in found
