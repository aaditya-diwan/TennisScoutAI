import sys
from pathlib import Path

# Make both `tennisscout` and `evals` importable when running pytest from anywhere.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
