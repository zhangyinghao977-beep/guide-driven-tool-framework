"""Replay the four independent execution controls without overwriting their evidence."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SPECS = {
    "nested_quantifiers": ("--out", ("domains", "tables", "rows", "cohorts",
        "scope_negative_controls", "old_flat_reader_rejects_NB",
        "shared_bad_registration", "unguarded_fault_controls")),
    "ranking_delivery": ("--output", ("domains", "physical_tables_scale", "physical_rows_scale",
        "counters", "seven_rows", "separate_boundary_controls")),
    "cache_coverage": ("--output", ("domains_per_cohort", "physical_tables", "rows_v1", "rows_v2",
        "hot_cache_tables", "hot_cache_rows", "cohorts")),
    "live_sql_templates": ("--output", ("domains_per_cohort", "physical_tables", "rows_initial",
        "rows_final", "cohorts")),
}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domains", type=int, default=30)
    args = parser.parse_args()
    if args.domains < 1:
        parser.error("domains must be positive")
    # Replays always go to a fresh temp directory, never over recorded JSON.
    output = Path(tempfile.mkdtemp(prefix="guide_execution_followup_"))
    env = {**os.environ, "TOOL_PROTOTYPE": str(ROOT / "prototype"), "PYTHONUTF8": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0"}
    print(f"Replay output: {output}", flush=True)
    for name, (flag, keys) in SPECS.items():
        out = output / (name + ".json")
        command = [sys.executable, "-B", str(HERE / (name + ".py")), "--domains", str(args.domains),
                   flag, str(out)]
        if name != "nested_quantifiers":
            command += ["--repo", str(ROOT)]
        with (output / (name + ".log")).open("w", encoding="utf-8") as stream:
            subprocess.run(command, env=env, cwd=output, stdout=stream, stderr=subprocess.STDOUT, check=True)
        actual = json.loads(out.read_text(encoding="utf-8"))
        reference = json.loads((HERE / (name + ".recorded.json")).read_text(encoding="utf-8"))
        if args.domains == 3000:
            for key in keys:
                if actual[key] != reference[key]:
                    raise AssertionError(f"{name}: deterministic evidence differs at {key}")
            print(f"{name}: full replay, recorded non-timing outcomes match", flush=True)
        else:
            print(f"{name}: {args.domains}-domain assertions passed", flush=True)

if __name__ == "__main__":
    main()
