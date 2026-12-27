"""Guided architecture tour; reuses existing demos and test cases, no new runtime."""
from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
SECTIONS = (
    ("01 | Same Host: installation, knowledge frames, and JOIN field-use",
     ("prototype/demo_unified.py",)),
    ("02 | Field-use and exact set constraints",
     ("-m", "unittest", "discover", "-s", "prototype", "-p", "test_usage_rules.py", "-v"),
     ("-m", "unittest", "discover", "-s", "prototype", "-p", "test_join_field_sets.py", "-v")),
    ("03 | Independent access and actual SQL scope",
     ("-m", "unittest", "discover", "-s", "prototype", "-p", "test_sql_scope.py", "-v")),
    ("04 | Workflow composition (receiving example, not an inventory write)",
     ("-m", "unittest", "discover", "-s", "prototype", "-p", "test_receiving_tool.py", "-v")),
    ("05 | Request identity, receipts and readback-only recovery",
     ("-m", "unittest", "discover", "-s", "prototype", "-p", "test_request_lifecycle.py", "-v")),
    ("06 | Additive publication: current foundation of Git-style governance",
     ("-m", "unittest", "discover", "-s", "prototype", "-p", "test_additive_publication.py", "-v")),
)


def main():
    print("Architecture tour | separate synthetic examples, not an integrated invoice pipeline.", flush=True)
    print("Read docs/ARCHITECTURE_TOUR.zh.md for the story, design goals and evidence boundaries.", flush=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    for title, *commands in SECTIONS:
        print("\n=== " + title + " ===", flush=True)
        for args in commands:
            subprocess.run([sys.executable, *args], cwd=ROOT, env=env, check=True)
    print("\nTour finished. Each test retains its own conditions and denominator.", flush=True)
    print("Full regression: python -m unittest discover -s prototype -p 'test_*.py' -q", flush=True)
    print("Independent branch study: python benchmarks/run.py branches", flush=True)
    print("Optional OCR study: python benchmarks/run.py ocr_query (requires OCR dependencies)", flush=True)


if __name__ == "__main__":
    main()
