"""Starting command-line programs (git, Python) without a terminal window popping up.

A Windows app without a console of its own (the standalone designer) opens a new console
window for every command-line program it starts, unless it asks not to. Qt's QProcess
already asks; ``subprocess`` needs this flag.
"""

import subprocess
import sys

NO_WINDOW: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
