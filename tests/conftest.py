"""Tests import the ogui package from the repository root, as app.py does."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
