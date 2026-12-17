import pytest


@pytest.fixture(autouse=True)
def private_settings(tmp_path_factory, monkeypatch):
    """Tests never touch the real list of recent games."""
    monkeypatch.setenv("ARCADE_DESIGNER_SETTINGS", str(tmp_path_factory.mktemp("settings")))
