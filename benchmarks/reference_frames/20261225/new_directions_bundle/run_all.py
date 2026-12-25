"""Run all 3 standalone prototypes and save verified outputs to results.json."""
import json
from pathlib import Path
import platform

import exp_a_tuple_auth as exp_a
import exp_b_policy_arbitration as exp_b
import exp_c_write_recovery as exp_c


def main():
    results = {
        "python": platform.python_version(),
        "experiment_a_tuple_auth": exp_a.run(),
        "experiment_b_policy_arbitration": exp_b.run(),
        "experiment_c_write_recovery": exp_c.run(n_trials=200, seed=20261225),
    }
    out_path = Path(__file__).with_name("results.json")
    out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
