import sys
from pathlib import Path

# Make skills/remixer/scripts importable in tests
SCRIPTS_DIR = Path(__file__).parent / "skills" / "remixer" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
