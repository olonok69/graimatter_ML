"""Disclosure checks using the official AI-SDC toolkit (the sacroml package).

The green paper's safe wrappers and attack simulations are maintained at
https://github.com/AI-SDC/SACRO-ML and installed with `pip install sacroml`.

This script trains two trees on the same synthetic cohort as run_demo.py:

- an unconstrained decision tree
- a SafeDecisionTreeClassifier, whose hyperparameters are corrected from the
  package rules file before fitting

It then runs the package's worst-case membership attack, structural attack,
and attribute inference attack. Likelihood-ratio attack (LiRA) is part of the
same package; the upstream example uses 100 shadow models, so it is left out
of this short run.

From the repository root:

    uv run python demo/run_sacroml_demo.py

Walkthrough of the code and its output: docs/guide/Demo_Guide_EN.md, section 2
(Spanish: docs/guide/Guia_Demos_ES.md). The comments below cite it as "Demo guide §2.N".
"""

from __future__ import annotations

# Standard library: contextlib and io let us capture text the package prints itself; json prints dicts;
# sys and Path set up the import path.
import contextlib
import io
import json
import sys
from pathlib import Path

# numpy for arrays; a plain scikit-learn tree for the unconstrained model.
import numpy as np
from sklearn.tree import DecisionTreeClassifier

# Put demo/ on the import path so graimatter_demo (shared with demo 1) can be imported.
DEMO_DIR = Path(__file__).resolve().parent
if str(DEMO_DIR) not in sys.path:
    sys.path.insert(0, str(DEMO_DIR))

# The official SACRO-ML package: three attacks, the Target container they all take, the package's own
# safe tree, and its version number. Then demo 1's cohort code, so both demos use the same data.
# "noqa: E402" tells the linter that importing after the sys.path edit is deliberate.
from sacroml.attacks.attribute_attack import AttributeAttack  # noqa: E402
from sacroml.attacks.structural_attack import StructuralAttack  # noqa: E402
from sacroml.attacks.target import Target  # noqa: E402
from sacroml.attacks.worst_case_attack import WorstCaseAttack  # noqa: E402
from sacroml.safemodel.classifiers import SafeDecisionTreeClassifier  # noqa: E402
from sacroml.version import __version__ as SACROML_VERSION  # noqa: E402

from graimatter_demo.cohort import CLINICAL, hold_out_for_tre, sample_cohort  # noqa: E402

# Same seed and sizes as demo 1, so the cohort and the split are identical. Reports go to demo/output/sacroml/.
SEED = 7
N_ROWS = 1000
N_NOISE = 10
OUTPUT = DEMO_DIR / "output" / "sacroml"
# int64 is treated as categorical by AttributeAttack. float64 is quantitative.
FEATURE_ENCODINGS = ("float64", "int64", "int64", "int64", "int64", "int64")


# Same helper as in demo 1: print each line and keep it for the saved report. flush=True shows each line
# at once, because the package's attacks can take a while between lines.
class Report:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def p(self, text: str = "") -> None:
        print(text, flush=True)
        self.lines.append(text)

    def save(self, path: Path) -> None:
        path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")


# Section header: blank line, rule of "=", title, rule.
def _section(report: Report, title: str) -> None:
    report.p("")
    report.p("=" * 78)
    report.p(title)
    report.p("=" * 78)


# Print floats with three decimals, None as "n/a", anything else as plain text.
def _fmt(value) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def make_target(model, train_x, train_y, test_x, test_y, name: str) -> Target:
    """Wrap a fitted model the way the sacroml examples do (Demo guide §2.2)."""
    # Target bundles the model with its training and test rows, so each attack can query it. The "_orig" copies
    # are the rows before any preprocessing; here there is none, so they are the same arrays.
    target = Target(
        model=model,
        dataset_name=name,
        X_train=train_x,
        y_train=train_y,
        X_test=test_x,
        y_test=test_y,
        X_train_orig=train_x,
        y_train_orig=train_y,
        X_test_orig=test_x,
        y_test_orig=test_y,
    )
    # Describe the six clinical columns (name, column position, type), which the attribute attack needs.
    for index, (feature_name, encoding) in enumerate(zip(CLINICAL, FEATURE_ENCODINGS)):
        target.add_feature(feature_name, [index], encoding)
    return target


# Dig every AUC value out of an attack's nested JSON report (one per repetition of the attack).
def _aucs(attack_report: dict) -> list[float]:
    experiment = attack_report.get("attack_experiment_logger", {})
    instances = experiment.get("attack_instance_logger", {})
    found: list[float] = []
    # Each instance may hold one dict of metrics or a list of them; collect the "AUC" of each.
    for metrics in instances.values():
        rows = metrics if isinstance(metrics, list) else [metrics]
        for row in rows:
            if isinstance(row, dict) and "AUC" in row:
                found.append(float(row["AUC"]))
    return found


# Print the worst-case attack: mean, min and max AUC over the repetitions, and how many repetitions
# were above the range a random attacker would give (the package's "null band").
def _print_worst_case(report: Report, attack_report: dict) -> None:
    aucs = _aucs(attack_report)
    global_metrics = attack_report.get("metadata", {}).get("global_metrics", {})
    if aucs:
        report.p(
            f"  membership AUC over {len(aucs)} repetitions: "
            f"mean {_fmt(float(np.mean(aucs)))}, "
            f"min {_fmt(min(aucs))}, max {_fmt(max(aucs))}"
        )
        report.p(
            "  This attack scores rows by predicted probability only. A tree of pure leaves "
            "gives extreme probabilities to training rows and to set-aside rows, so the AUC "
            "can sit near 0.5 even when the tree has memorised."
        )
    else:
        report.p("  no AUC values were returned")
    if global_metrics:
        report.p(
            "  repetitions with AUC above the package null band: "
            f"{global_metrics.get('n_sig_auc_p_vals', 'n/a')} "
            f"(null AUC range {_fmt(global_metrics.get('null_auc_3sd_range'))})"
        )


# One line for one categorical field. The package reports a tuple per side:
# (correct guesses, unique guesses, baseline, number of possible values, number of rows).
def _guess_line(name: str, train, test) -> str:
    """Format (correct, guesses, baseline, n_values, n_rows) from AttributeAttack."""
    if not (isinstance(train, (list, tuple)) and isinstance(test, (list, tuple))):
        return f"  {name}: train {train}, set-aside {test}"
    # Unpack correct and total unique guesses for training rows and set-aside rows.
    correct_train, guesses_train = train[0], train[1]
    correct_test, guesses_test = test[0], test[1]
    n_rows = train[4] if len(train) > 4 else "?"
    # No unique guess on either side: the attack abstained everywhere.
    if guesses_train == 0 and guesses_test == 0:
        return (
            f"  {name}: no unique guess on {n_rows} training rows or the set-aside "
            f"({train[3]} values)"
        )
    return (
        f"  {name}: training {correct_train}/{guesses_train} unique guesses correct "
        f"out of {n_rows} rows; set-aside {correct_test}/{guesses_test}"
    )


# Print the attribute attack: one line per categorical field, then one per numeric ("quantitative") field.
def _print_attribute(report: Report, attack_report: dict) -> None:
    experiment = attack_report.get("attack_experiment_logger", {})
    instances = experiment.get("attack_instance_logger", {})
    metrics = instances.get("instance_0", {})
    if not isinstance(metrics, dict):
        report.p("  no attribute results")
        return
    # Categorical fields (int64 columns) and quantitative fields (float64 columns) are reported separately.
    categorical = metrics.get("categorical", [])
    quantitative = metrics.get("quantitative", [])
    if not categorical and not quantitative:
        report.p("  no attribute results")
        return
    for feature in categorical:
        report.p(_guess_line(feature.get("name", "?"), feature.get("train"), feature.get("test")))
    for feature in quantitative:
        report.p(
            f"  {feature.get('name')}: fraction of rows reconstructed within the package bound, "
            f"training {_fmt(feature.get('train'))}, set-aside {_fmt(feature.get('test'))}"
        )


# Print the structural attack's flags (e.g. k_anonymity_risk) on one line as JSON.
def _print_structural(report: Report, attack_report: dict) -> None:
    experiment = attack_report.get("attack_experiment_logger", {})
    instances = experiment.get("attack_instance_logger", {})
    metrics = instances.get("instance_0", {})
    if not isinstance(metrics, dict):
        report.p(f"  {metrics}")
        return
    # Keep only simple values (flags and numbers), plus k_anonymity and outcome, to keep the line short.
    interesting = {
        key: value
        for key, value in metrics.items()
        if not isinstance(value, (list, dict)) or key in {"k_anonymity", "outcome"}
    }
    # If nothing simple was found, at least list the first 8 keys and their types.
    if not interesting:
        interesting = {key: type(value).__name__ for key, value in list(metrics.items())[:8]}
    report.p("  " + json.dumps(interesting, default=str))
    if metrics.get("k_anonymity_risk") is True:
        report.p(
            "  A leaf is marked risky when it holds fewer than 10 training rows. "
            "The package log states that threshold."
        )


def assess(report: Report, label: str, model, train_x, train_y, test_x, test_y) -> dict:
    """Run the three official attacks used for a TRE export check (Demo guide §2.2).

    Each attack writes report.json under demo/output/sacroml/<model>/<attack>/; the _print_*
    helpers above read the numbers back from those reports.
    """
    _section(report, label)
    report.p(
        # Accuracy on training rows and on the TRE's set-aside rows; a big gap means memorisation.
        f"Training accuracy {_fmt(float(model.score(train_x, train_y)))}, "
        f"set-aside accuracy {_fmt(float(model.score(test_x, test_y)))}."
    )
    # Only the package's safe tree records its smallest leaf size.
    if hasattr(model, "k_anonymity"):
        report.p(f"Safe-wrapper leaf k-anonymity: {model.k_anonymity}.")

    # Wrap the model with its data, and choose an output folder named after the model (spaces -> underscores).
    target = make_target(model, train_x, train_y, test_x, test_y, label)
    out = OUTPUT / label.replace(" ", "_")

    report.p("Worst-case membership attack (sacroml.attacks.worst_case_attack):")
    # Scores rows by predicted probabilities only, without the true label. On pure leaves that gives
    # an AUC near 0.5 even for a tree that memorised every row (Demo guide §2.2).
    # 3 repetitions of the attack, plus 1 "dummy" run on random data to estimate what chance looks like.
    worst = WorstCaseAttack(
        n_reps=3,
        n_dummy_reps=1,
        output_dir=str(out / "worst_case"),
        write_report=True,
    )
    # Run it; the package returns the same report it writes to disk.
    worst_report = worst.attack(target)
    _print_worst_case(report, worst_report)

    report.p("Structural attack (sacroml.attacks.structural_attack):")
    # Structural attack: opens the model itself (no queries) and checks leaf sizes and similar risks.
    structural = StructuralAttack(output_dir=str(out / "structural"), write_report=True)
    _print_structural(report, structural.attack(target))

    report.p("Attribute inference (sacroml.attacks.attribute_attack), clinical fields only:")
    # Attribute attack on the six clinical fields, using one CPU so the run is reproducible.
    attribute = AttributeAttack(
        n_cpu=1,
        output_dir=str(out / "attribute"),
        write_report=True,
    )
    _print_attribute(report, attribute.attack(target))
    report.p(f"JSON and PDF reports: {out}")
    # Return the membership AUCs for the release gate (run_gate.py).
    return {"membership_aucs": _aucs(worst_report)}


def main() -> dict:
    report = Report()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    # Same start as demo 1: empty report, output folder, one random generator with seed 7.
    rng = np.random.default_rng(SEED)

    _section(report, "SACRO-ML disclosure-control demo")
    report.p(
        f"sacroml {SACROML_VERSION}, from https://github.com/AI-SDC/SACRO-ML. "
        "Same synthetic cohort as the hand-written demo. No real patients."
    )

    # Same seed and same calls as run_demo.py, so the cohort and the split are demo 1's (§0.3).
    features, target_y = sample_cohort(N_ROWS, rng, n_noise=N_NOISE)
    # Split 500 / 500 and select the rows, exactly as demo 1 does.
    researcher_ids, holdout_ids = hold_out_for_tre(N_ROWS, rng, holdout_fraction=0.5)
    train_x, train_y = features[researcher_ids], target_y[researcher_ids]
    test_x, test_y = features[holdout_ids], target_y[holdout_ids]
    report.p(f"Researcher rows: {len(train_y)}. TRE set-aside rows: {len(test_y)}.")

    # Demo guide §2.1: the package's wrapper flags, then corrects, a leaf of 1 (its rules file
    # says 5); request_release() runs no attacks; posthoc_check() catches an edit after fit().
    _section(report, "Safe wrapper before fitting")
    # The constructor prints its own preliminary check. Capture that so this report
    # states the result once.
    # Everything printed inside a "with contextlib.redirect_stdout(io.StringIO())" block goes into a throwaway
    # buffer instead of the screen.
    with contextlib.redirect_stdout(io.StringIO()):
        unsafe_safe = SafeDecisionTreeClassifier(
            min_samples_leaf=1, max_depth=None, random_state=SEED
        )
    # Ask the package to check the requested settings WITHOUT correcting them: it reports min_samples_leaf=1 as
    # disclosive.
    message, disclosive = unsafe_safe.preliminary_check(verbose=False, apply_constraints=False)
    report.p(message.strip())
    report.p(f"Package flags this configuration as disclosive: {disclosive}.")

    with contextlib.redirect_stdout(io.StringIO()):
        corrected = SafeDecisionTreeClassifier(
            min_samples_leaf=1, max_depth=None, random_state=SEED
        )
    # Same request, but this time let the package correct the settings from its rules file.
    corrected_message, _ = corrected.preliminary_check(verbose=False, apply_constraints=True)
    report.p(corrected_message.strip())
    report.p(
        "The package rules file sets the minimum leaf size to "
        f"{corrected.get_params().get('min_samples_leaf')}. "
        "That is the published GRAIMATTER example value, and it is looser than the "
        "leaf size of 20 used by the hand-written demo."
    )
    # Train the corrected tree and ask the package for a release recommendation (written to target.yaml).
    corrected.fit(train_x, train_y)
    release_dir = OUTPUT / "safe_release"
    with contextlib.redirect_stdout(io.StringIO()):
        corrected.request_release(path=str(release_dir), ext="pkl")
    # Read target.yaml back and pick out the "recommendation:" line (or "not recorded" if there is none).
    release_text = (release_dir / "target.yaml").read_text(encoding="utf-8")
    recommendation = next(
        (line.split(":", 1)[1].strip() for line in release_text.splitlines() if line.startswith("  recommendation:")),
        "not recorded",
    )
    report.p(f"request_release() recommendation: {recommendation}.")
    report.p(
        "That call did not run attacks. Passing a Target into request_release() also "
        "starts the package's LiRA run, which the upstream example sets to 100 shadow models."
    )

    with contextlib.redirect_stdout(io.StringIO()):
        tampered = SafeDecisionTreeClassifier(min_samples_leaf=5, random_state=SEED)
        tampered.preliminary_check(verbose=False, apply_constraints=True)
    # Tamper test: fit with a leaf of 5, then change the parameter to 1 after fitting.
    # posthoc_check() compares the model with what it was at fit() and should flag the change.
    tampered.fit(train_x, train_y)
    tampered.min_samples_leaf = 1
    tamper_message, tamper_disclosive = tampered.posthoc_check()
    report.p(
        "Changing min_samples_leaf after fit() is flagged by posthoc_check(): "
        f"disclosive={tamper_disclosive}."
    )
    report.p(tamper_message.strip())

    # A plain scikit-learn tree with no limits, the same unsafe model as demo 1 section 4.
    plain = DecisionTreeClassifier(min_samples_leaf=1, max_depth=None, random_state=SEED)
    plain.fit(train_x, train_y)

    # Demo guide §2.2: the three attacks on both trees.
    unconstrained = assess(report, "unconstrained tree", plain, train_x, train_y, test_x, test_y)
    candidate = assess(report, "safe wrapper tree", corrected, train_x, train_y, test_x, test_y)

    _section(report, "Where to read the package reports")
    report.p(
        "Each attack writes report.json and report.pdf under demo/output/sacroml/. "
        "Those files are the TRE output the package is built to produce."
    )
    # Save the printed report to demo/output/sacroml/sacroml_report.txt.
    report.save(OUTPUT / "sacroml_report.txt")
    # The numbers above, for demo/run_gate.py. Nothing here is recomputed.
    # compliance_gate/tolerances.py, demo2_readings(), reads them (Demo guide §8.3).
    return {
        "sacroml_version": SACROML_VERSION,
        "unsafe_config_flagged": bool(disclosive),
        "posthoc_edit_flagged": bool(tamper_disclosive),
        "candidate": candidate,
        "unconstrained": unconstrained,
    }


# Run main() only when executed directly, not when run_gate.py imports this file.
if __name__ == "__main__":
    main()
