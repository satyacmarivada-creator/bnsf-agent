"""Keep tests away from the real demo database, even when importing agent.py reloads data."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["BNSF_DB"] = str(Path(tempfile.mkdtemp()) / "import.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
