"""Lets this folder's helper modules (model_fakes, ...) be imported by name, as pytest's importlib mode does not."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
