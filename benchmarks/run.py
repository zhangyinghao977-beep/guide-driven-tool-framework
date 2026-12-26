"""Run the active synthetic diagnostics in an isolated temporary directory.

Original measurements belong to their pinned historical snapshot, not a new run.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
# (date, directory, scripts, extra source inputs)
ENTRIES = {
    "collision": ("20261224", "collision", ["collision_test.py"], []),
    "impact": ("20261224", "impact", ["impact_test.py"], []),
    "continuous": ("20261224", "continuous", ["continuous.py"], ["publication/engine.py"]),
    "publication": ("20261224", "publication", ["durable.py"], []),
    "branches": ("20261224", "branches", ["branches.py"], ["publication/engine.py", "publication/durable.py"]),
    "ocr_query": ("20261224", "ocr_query", ["workflow.py"], ["ocr_query/high_review_guide.json", "ocr_query/standard_guide.json"]),
    "hot_access": ("20261224", "hot_access", ["benchmark.py", "coded_driver.py", "serial_driver.py"], ["hot_access/queries.json"]),
    "hot_scope_check": ("20261224", "hot_access", ["test_scope_contract.py"], []),
    "sql_reuse": ("20261225", "sql_reuse", ["benchmark.py"], []),
    "sql_reuse_controls": ("20261225", "sql_reuse", ["construction_sweep.py", "permission_control.py"], []),
    "usage_tree": ("20261225", "usage_tree", ["benchmark.py"], []),
    "independent_fallback": ("20261225", "independent_fallback", ["benchmark.py"], []),
    "reference_composition": ("20261225", "reference_composition", ["benchmark.py"], ["composition_fixture.py"]),
    "registered_composition": ("20261225", "registered_composition", ["benchmark.py"], ["registered_composition/composition_registry.json", "composition_fixture.py"]),
    "composition_policy": ("20261225", "composition_policy", ["benchmark.py"], ["composition_policy/policy.json"]),
    "new_directions": ("20261225", "new_directions_bundle", ["run_all.py", "test_boundaries.py"], []),
    "client_contract": ("20261225", "client_contract", ["test_contract.py"], []),
}


def main(date=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", choices=[name for name, spec in ENTRIES.items()
                                               if date is None or spec[0] == date])
    args = parser.parse_args()
    date, folder, scripts, inputs = ENTRIES[args.experiment]
    base = ROOT / "reference_frames" / date
    work = Path(tempfile.mkdtemp(prefix="guide_" + args.experiment + "_"))
    for file in (base / folder).glob("*.py"):
        shutil.copy2(file, work / file.name)
    for name in inputs:
        file = base / name
        shutil.copy2(file, work / file.name)
    # Preserve the original relative import convention for historical diagnostics.
    prototype = work / "repo" / "prototype"
    prototype.parent.mkdir()
    shutil.copytree(ROOT.parent / "prototype", prototype,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    env = {**os.environ, "PYTHONHASHSEED": "0",
           "PYTHONPATH": os.pathsep.join([str(prototype), os.environ.get("PYTHONPATH", "")])}
    print(f"Output directory: {work}", flush=True)
    for script in scripts:
        script_env = {**env, "BENCH_WORKERS": "1"} if script == "serial_driver.py" else env
        subprocess.run([sys.executable, str(work / script)], cwd=work, env=script_env, check=True)


if __name__ == "__main__":
    main()
