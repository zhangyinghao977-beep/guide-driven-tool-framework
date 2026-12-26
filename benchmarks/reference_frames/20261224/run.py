"""Compatibility entry point; the implementation lives in benchmarks/run.py."""
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from run import main
    main("20261224")
