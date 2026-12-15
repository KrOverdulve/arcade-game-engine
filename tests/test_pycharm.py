import sys
import xml.etree.ElementTree as ET

from arcade_designer import pycharm


def test_tool_xml_is_valid_and_portable():
    for windows, command in ((False, "$PyInterpreterDirectory$/arcade-designer-gui"),
                             (True, "$PyInterpreterDirectory$\\arcade-designer-gui.exe")):
        root = ET.fromstring(pycharm.tool_xml(windows=windows))
        options = {o.get("name"): o.get("value") for o in root.iter("option")}
        assert root.get("name") == "Arcade Designer"
        assert options == {"COMMAND": command, "PARAMETERS": "$ProjectFileDir$",
                           "WORKING_DIRECTORY": "$ProjectFileDir$"}


def test_install_into_found_config_folders(tmp_path, monkeypatch):
    if sys.platform == "darwin":
        root = tmp_path / "Library" / "Application Support" / "JetBrains"
    elif sys.platform == "win32":
        root = tmp_path / "Roaming" / "JetBrains"
        monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    else:
        root = tmp_path / ".config" / "JetBrains"
    (root / "PyCharm2025.2").mkdir(parents=True)
    (root / "PyCharmCE2024.3" / "tools").mkdir(parents=True)
    (root / "IntelliJIdea2025.2").mkdir(parents=True)

    folders = pycharm.config_folders(home=tmp_path)
    assert [f.name for f in folders] == ["PyCharm2025.2", "PyCharmCE2024.3"]
    written = pycharm.install_tool(folders)
    assert all(p.read_text() == pycharm.tool_xml() for p in written)
    assert not (root / "IntelliJIdea2025.2" / "tools").exists()


def test_files_open_inside_the_game_folder_project(tmp_path):
    from arcade_designer.editor.support import pycharm_arguments

    main = tmp_path / "game_controller.py"
    assert pycharm_arguments(tmp_path) == [str(tmp_path)]
    assert pycharm_arguments(tmp_path, main) == [str(tmp_path), str(main)]
    assert pycharm_arguments(tmp_path, main, 12) == [str(tmp_path), "--line", "12", str(main)]
