"""Replay independent synthetic experiments without overwriting recorded evidence."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ENTRIES = {
    "sql_reuse": ("sql_reuse", ["benchmark.py"]),
    "sql_reuse_controls": ("sql_reuse", ["construction_sweep.py", "permission_control.py"]),
    "usage_tree": ("usage_tree", ["benchmark.py"]),
    "independent_fallback": ("independent_fallback", ["benchmark.py"]),
    "reference_composition": ("reference_composition", ["benchmark.py"]),
    "registered_composition": ("registered_composition", ["benchmark.py"]),
    "composition_policy": ("composition_policy", ["benchmark.py"]),
    "new_directions": ("new_directions_bundle", ["run_all.py", "test_boundaries.py"]),
    "client_contract": ("client_contract", ["test_contract.py"]),
}
p = argparse.ArgumentParser(description=__doc__)
p.add_argument("experiment", choices=ENTRIES)
args = p.parse_args()
folder, scripts = ENTRIES[args.experiment]
work = Path(tempfile.mkdtemp(prefix="guide_20261225_"))
for file in (HERE / folder).iterdir():
    if file.is_file() and file.suffix in {".py", ".json"}:
        shutil.copy2(file, work / file.name)
if folder == "client_contract":
    # Retain original public prototype and its knowledge files.
    shutil.copytree(HERE.parents[2] / "prototype", work / "prototype",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
print(f"Output directory: {work}", flush=True)
for script in scripts:
    subprocess.run([sys.executable, str(work / script)], cwd=work, check=True)
