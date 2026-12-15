"""Test setup. All test data is made up unless a test says it reads a project file."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
