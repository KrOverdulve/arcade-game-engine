"""Entry point of the standalone app (PyInstaller freezes this file)."""

import sys

from arcade_designer.editor.app import main

if __name__ == "__main__":
    sys.exit(main())
