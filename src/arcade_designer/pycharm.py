"""PyCharm integration: an External Tool "Open in Arcade Designer".

PyCharm reads external tools from ``<config>/tools/*.xml``. The tool starts
``arcade-designer-gui`` from the project's own interpreter folder
(``$PyInterpreterDirectory$``), so it works in every student's virtual environment
as long as the designer is installed there, next to arcade.
"""

import os
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

TOOL_FILE = "ArcadeDesigner.xml"


def tool_xml(windows: bool | None = None) -> str:
    windows = sys.platform == "win32" if windows is None else windows
    command = r"$PyInterpreterDirectory$\arcade-designer-gui.exe" if windows else "$PyInterpreterDirectory$/arcade-designer-gui"
    return (
        '<toolSet name="Arcade Designer">\n'
        '  <tool name="Open in Arcade Designer" description="Open this project in the Arcade Designer" '
        'showInMainMenu="true" showInEditor="true" showInProject="true" showInSearchPopup="true" '
        'disabled="false" useConsole="false" showConsoleOnStdOut="false" showConsoleOnStdErr="true" '
        'synchronizeAfterRun="true">\n'
        "    <exec>\n"
        f"      <option name=\"COMMAND\" value={quoteattr(command)} />\n"
        '      <option name="PARAMETERS" value="$ProjectFileDir$" />\n'
        '      <option name="WORKING_DIRECTORY" value="$ProjectFileDir$" />\n'
        "    </exec>\n"
        "  </tool>\n"
        "</toolSet>\n"
    )


def config_folders(home: Path | None = None) -> list[Path]:
    """PyCharm's configuration folders on this computer, newest version last."""
    home = Path.home() if home is None else home
    if sys.platform == "darwin":
        root = home / "Library" / "Application Support" / "JetBrains"
    elif sys.platform == "win32":
        root = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "JetBrains"
    else:
        root = home / ".config" / "JetBrains"
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith("PyCharm"))


def install_tool(folders: list[Path]) -> list[Path]:
    """Write the tool into each folder's tools/ directory; returns the files written."""
    written = []
    for folder in folders:
        target = folder / "tools" / TOOL_FILE
        target.parent.mkdir(exist_ok=True)
        target.write_text(tool_xml(), encoding="utf-8")
        written.append(target)
    return written
