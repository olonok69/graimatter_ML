"""Run the demos and judge their results against regulatory controls and tolerances.

The pattern comes from safety-trust-engine: controls mapped to evidence, numeric
tolerances, ``not_evidenced`` for controls whose demo did not run, and a JSON and
Markdown report. The script exits with 1 when a category breaches its tolerance
or a selected control is not evidenced, so CI can block on it.

Run from the repository root:

    python demo/run_gate.py                          # demos 1-4, packs eu_uk, nist_aml, graimatter
    python demo/run_gate.py --regimes us             # NIST AI RMF and federal model risk management
    python demo/run_gate.py --demos 1,3,4 --accept-missing 2
    python demo/run_gate.py --fail-under evasion.self_reported=0.5

Demo 2 needs sacroml. Without it, demo 2 is skipped and its controls are not
evidenced; ``--accept-missing 2`` says so explicitly instead of failing the run.

Walkthrough of the gate, its options and its report: docs/guide/Demo_Guide_EN.md, section 8
(Spanish: docs/guide/Guia_Demos_ES.md).
"""

from __future__ import annotations

# Standard library only: argparse reads the command-line options, contextlib and io hide the demos' own output,
# importlib imports a demo script by name, sys and Path set up paths and the exit code.
import argparse
import contextlib
import importlib
import io
import sys
from pathlib import Path

# Put demo/ on the import path, then import the gate's three parts: the controls and regime packs,
# the report builder and writers, and the table of metrics with their tolerances.
DEMO_DIR = Path(__file__).resolve().parent
if str(DEMO_DIR) not in sys.path:
    sys.path.insert(0, str(DEMO_DIR))

from compliance_gate.controls import DEMO1, DEMO2, DEMO3, DEMO4, REGIME_PACKS  # noqa: E402
from compliance_gate.gate import build_report, write_json, write_markdown  # noqa: E402
from compliance_gate.tolerances import METRICS  # noqa: E402

# Which script holds each demo's main(), and where the gate writes its report.
SCRIPTS = {DEMO1: "run_demo", DEMO2: "run_sacroml_demo", DEMO3: "run_aml_demo", DEMO4: "run_supply_chain_demo"}
OUTPUT = DEMO_DIR / "output" / "gate"


# Turn what the user typed ("1,3,4", "demo2", "1 3") into a clean list such as ["demo1", "demo3", "demo4"].
def _demo_names(values: list[str]) -> list[str]:
    names: list[str] = []
    for value in values:
        # Accept commas or spaces; add the "demo" prefix if missing; reject unknown demos; skip duplicates.
        for part in value.replace(",", " ").split():
            name = part if part.startswith("demo") else f"demo{part}"
            if name not in SCRIPTS:
                raise SystemExit(f"unknown demo {part!r}; use 1, 2, 3 or 4")
            if name not in names:
                names.append(name)
    return names


# Turn "--fail-under evasion.self_reported=0.5" into {"evasion.self_reported": 0.5}, checking the metric exists.
def _limits(values: list[str]) -> dict[str, float]:
    limits: dict[str, float] = {}
    for value in values:
        # partition splits at the first "=": name, the "=" itself (empty if missing) and the number.
        name, sep, number = value.partition("=")
        if not sep or name not in METRICS:
            raise SystemExit(f"--fail-under takes metric=value; metrics: {', '.join(METRICS)}")
        limits[name] = float(number)
    return limits


def run_demos(names: list[str], show: bool = False) -> dict[str, dict]:
    """Run each demo's main() and keep what it returns. Demo 2 is skipped if sacroml is missing.

    Demo guide §8.1, step 2: the result maps demo name to the dictionary its main() returned.
    """
    evidence: dict[str, dict] = {}
    for name in names:
        try:
            # Import the demo script by name (e.g. run_demo). Demo 2 needs sacroml; if it is not installed, skip demo
            # 2
            # and carry on, but let any other missing module stop the run.
            module = importlib.import_module(SCRIPTS[name])
        except ModuleNotFoundError as error:
            if name == DEMO2 and (error.name or "").startswith("sacroml"):
                print(f"{name}: skipped, sacroml is not installed (pip install sacroml)")
                continue
            raise
        print(f"{name}: running {SCRIPTS[name]}.py")
        # Unless --show-demos was given, send the demo's printed report to a throwaway buffer.
        sink = contextlib.nullcontext() if show else contextlib.redirect_stdout(io.StringIO())
        with sink:
            # Run the demo and keep the dict its main() returns: that is the evidence the gate judges.
            evidence[name] = module.main()
    return evidence


def main(argv: list[str] | None = None) -> int:
    # The command-line options. --help prints this file's docstring as the description.
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--demos", nargs="*", default=["1,2,3,4"], help="demos to run, e.g. 1,3,4 (default 1,2,3,4)")
    parser.add_argument(
        "--regimes",
        default="eu_uk,nist_aml,graimatter",
        help=f"comma-separated packs: {', '.join(REGIME_PACKS)}, or all",
    )
    parser.add_argument("--fail-under", nargs="*", default=[], metavar="METRIC=VALUE", help="override a tolerance")
    parser.add_argument(
        "--accept-missing",
        nargs="*",
        default=[],
        metavar="DEMO",
        help="demos declared out of scope: controls that need them are not evidenced but do not fail the run",
    )
    parser.add_argument("--out", type=Path, default=OUTPUT, help="where to write the report")
    parser.add_argument("--show-demos", action="store_true", help="print the demos' own reports too")
    # Read the options (argv=None means "use the real command line"; tests pass a list instead).
    args = parser.parse_args(argv)

    # Demo guide §8.1: run the demos, judge their numbers, write the report, exit 0 or 1.
    demos = _demo_names(args.demos)
    accepted = _demo_names(args.accept_missing) if args.accept_missing else []
    evidence = run_demos(demos, show=args.show_demos)
    # Judge every metric against its tolerance and every selected control against its evidence (gate.py).
    report = build_report(
        evidence,
        regimes=args.regimes.split(","),
        overrides=_limits(args.fail_under),
        accept_missing=accepted,
    )

    # Write the report twice, as JSON (for machines) and Markdown (for people); the file name lists the regimes.
    args.out.mkdir(parents=True, exist_ok=True)
    stem = "gate_" + "-".join(report.regimes)
    write_json(report, args.out / f"{stem}.json")
    write_markdown(report, args.out / f"{stem}.md")

    print()
    # Print one line per category (membership, evasion, ...) and then a count of control verdicts.
    for verdict in report.category_verdicts:
        print(f"  {verdict.category:<15} {'within tolerance' if verdict.within else 'BREACH'}")
    counts = {status: 0 for status in ("pass", "fail", "not_evidenced")}
    for verdict in report.control_verdicts:
        counts[verdict.status] += 1
    print(
        f"\nControls: {counts['pass']} pass, {counts['fail']} fail, {counts['not_evidenced']} not evidenced"
        f" ({sum(v.accepted for v in report.control_verdicts)} of them declared out of scope)."
    )
    print(f"Gate: {'PASS' if report.passed else 'FAIL'}. Report: {args.out / stem}.json and .md")
    # Exit code 0 = gate passed, 1 = failed; CI uses it to block a release.
    return 0 if report.passed else 1


# sys.exit() passes main()'s return value to the shell as the exit code.
if __name__ == "__main__":
    sys.exit(main())
