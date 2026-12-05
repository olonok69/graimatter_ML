"""Walk through a GRAIMATTER-style disclosure check on a synthetic cohort.

Run from the repository root:

    python demo/run_demo.py

Or from this directory:

    python run_demo.py

Walkthrough of the code and of every section it prints: docs/guide/Demo_Guide_EN.md,
section 1 (Spanish: docs/guide/Guia_Demos_ES.md). The comments below cite it as
"Demo guide §1.N", where N is the section number the report prints.
"""

# Lets type hints such as "list[str]" or "dict | None" work as plain text on every supported Python version.
from __future__ import annotations

# Standard library: json writes the data dictionary, register and snapshot files; sys edits the import path;
# Path builds file paths that work on Windows and Linux alike.
import json
import sys
from pathlib import Path

# Third-party libraries: joblib saves fitted models to disk (the same format a researcher would hand to a TRE),
# numpy holds the cohort as arrays, and scikit-learn supplies the two instance-based models used in section 6.
import joblib
import numpy as np
from sklearn.neighbors import KNeighborsClassifier
from sklearn.svm import SVC

# Demo guide §0.4: put demo/ on the import path so the script runs without installing anything.
# DEMO_DIR is the folder that holds this script (demo/), whatever folder you run it from.
DEMO_DIR = Path(__file__).resolve().parent
# Add demo/ to the front of Python's search path once, so "import graimatter_demo..." finds the local package.
if str(DEMO_DIR) not in sys.path:
    sys.path.insert(0, str(DEMO_DIR))

# The demo's own modules (demo/graimatter_demo/). "noqa: E402" tells the linter that importing after the
# sys.path edit above is deliberate. What each module does:
#   attacks.py: the three privacy attacks run on each candidate model (membership and attribute inference).
#   case_study.py: the Appendix E case, a tree trained with one planted person (section 2 of the report).
#   cohort.py: builds the fictional patient table and the TRE's set-aside split (section 1).
#   disclosure.py: the demo release policy (cut-offs) and the decide() function that applies it.
#   dp_sketch.py: differential privacy on a simple mean (section 3); query_gate.py: the row budget (section 8).
#   safe_model.py: the "safe wrapper" classes that correct hyperparameters and check the model before export.
from graimatter_demo.attacks import (  # noqa: E402
    attribute_risk_ratio,
    salem_synth_membership,
    worst_case_membership,
)
from graimatter_demo.case_study import (  # noqa: E402
    sweep_unknown_fields,
    train_case_study_model,
    unique_winner,
)
from graimatter_demo.cohort import (  # noqa: E402
    BP_LEVELS,
    WEIGHT_LEVELS,
    data_dictionary,
    hold_out_for_tre,
    sample_cohort,
)
from graimatter_demo.disclosure import (  # noqa: E402
    POLICY,
    accuracy,
    decide,
    file_type_allowed,
    size_ratio,
    stored_training_rows,
)
from graimatter_demo.dp_sketch import cherry_picked_release, inclusion_attack  # noqa: E402
from graimatter_demo.query_gate import QueryBudgetExceeded, QueryGate  # noqa: E402
from graimatter_demo.safe_model import (  # noqa: E402
    InstanceBasedModelError,
    SafeDecisionTreeClassifier,
    SafeKNeighborsClassifier,
    SafeSVC,
    leaf_k_anonymity,
)

# Every random draw below comes from this seed, in this order (Demo guide §0.4).
# The seed makes every run print exactly the same numbers, so the guides and slides can quote them.
SEED = 7
# Size of the fictional cohort: 1,000 rows, split 500 / 500 between researcher and TRE below.
N_ROWS = 1000
N_NOISE = 10  # noise columns with no label signal: what a deep tree memorises rows with (§0.3)
# constraints.json holds the TRE's hyperparameter limits (for a tree: min_samples_leaf, max_depth).
# OUTPUT is where the report, the JSON files and the saved models go.
CONSTRAINTS = DEMO_DIR / "constraints.json"
OUTPUT = DEMO_DIR / "output"
# Column positions in the feature table: column 3 is weight, column 4 is blood pressure (see cohort.py).
WEIGHT_INDEX = 3
BP_INDEX = 4


# A tiny helper: every line goes both to the screen and to a list, and save() writes that list to a file.
class Report:
    """Print each line and keep it, so the saved report is exactly what was on screen (§0.4)."""

    def __init__(self) -> None:
        # All printed lines, in order.
        self.lines: list[str] = []

    # Print one line and remember it.
    def p(self, text: str = "") -> None:
        print(text)
        self.lines.append(text)

    # Write every remembered line to disk, one per line.
    def save(self, path: Path) -> None:
        path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")


# Format a number with a fixed number of decimals; None (metric not available) prints "n/a",
# infinity prints "inf".
def _fmt(value, digits: int = 3) -> str:
    if value is None:
        return "n/a"
    if value == float("inf"):
        return "inf"
    return f"{value:.{digits}f}"


# Print a section header: a blank line, a rule of 78 "=" characters, the title, and another rule.
def _section(report: Report, title: str) -> None:
    report.p("")
    report.p("=" * 78)
    report.p(title)
    report.p("=" * 78)


# Print the result of one membership-inference attack (the dict returned by attacks.py), followed by
# "Working." lines that rebuild every number from raw counts so each figure can be checked by hand.
def _print_mia(report: Report, title: str, mia: dict) -> None:
    report.p(title)
    report.p(
        # Line 1: the headline metrics. AUC 0.5 means the attacker is guessing; advantage = |TPR - FPR|.
        f"  AUC {_fmt(mia['auc'])}   advantage {_fmt(mia['advantage'])}   "
        f"TPR {_fmt(mia['tpr'])}   FPR {_fmt(mia['fpr'])}"
    )
    report.p(
        # Line 2: the tail metrics. TPR at 10% FPR looks only at the attacker's most confident calls; FDIF compares
        # the top and bottom 10% of scores, with a permutation p-value.
        f"  TPR at 10% FPR {_fmt(mia['tpr_at_fpr_10'])}   "
        f"FDIF {_fmt(mia['fdif'])} (p={_fmt(mia['p_value'])})"
    )
    report.p(
        # Line 3: Bayes' rule in plain words. The same TPR/FPR means much less when few candidates are members.
        "  If the attacker flags a row as a member, the chance it really is one: "
        f"{_fmt(mia['probability_if_half_are_members'])} when half of candidates are members, "
        f"{_fmt(mia['probability_if_one_in_a_hundred_are_members'])} when 1 in 100 are."
    )
    # The raw counts behind every metric (how many rows, how many flagged, how many pairs...).
    c = mia["counts"]
    report.p(
        # Working line: TPR and FPR are simple fractions of flagged rows at the 0.5 threshold.
        f"  Working. Rows scored: {c['members']} members and {c['non_members']} set-aside. "
        f"Flagged (score >= 0.5): {c['members_flagged']} of {c['members']} members = TPR {_fmt(mia['tpr'])}, "
        f"{c['non_members_flagged']} of {c['non_members']} set-aside = FPR {_fmt(mia['fpr'])}; "
        f"advantage |{_fmt(mia['tpr'])} - {_fmt(mia['fpr'])}| = {_fmt(mia['advantage'])}."
    )
    report.p(
        # Working line: AUC is the share of (member, non-member) pairs where the member got the higher score; ties
        # count half.
        f"    AUC: {c['pairs']:,} member/set-aside pairs, member higher in {c['pairs_member_higher']:,}, "
        f"tied in {c['pairs_tied']:,}: ({c['pairs_member_higher']:,} + {c['pairs_tied']:,} / 2) / {c['pairs']:,} "
        f"= {_fmt(mia['auc'])}."
    )
    report.p(
        # Working line: go down the ranked scores until 10% of the non-members have been flagged; count members
        # caught.
        f"    TPR at 10% FPR: walking down from the top score, at most {c['false_alarms_allowed']} false alarms; "
        f"by then {c['tail_walk_members']} members are caught: {c['tail_walk_members']} / {c['members']} "
        f"= {_fmt(mia['tpr_at_fpr_10'])}."
    )
    # Recover the number of shuffles that were at least as extreme from the p-value formula p = (k + 1) / (n + 1).
    shuffles_as_extreme = round(mia["p_value"] * (mia["n_permutations"] + 1)) - 1
    report.p(
        # Working line: FDIF = share of members in the top tail minus share in the bottom tail.
        f"    FDIF: the top {c['tail_count']} scores hold {c['top_tail_members']} members, the bottom "
        f"{c['tail_count']} hold {c['bottom_tail_members']}: {c['top_tail_members']} / {c['tail_count']} - "
        f"{c['bottom_tail_members']} / {c['tail_count']} = {_fmt(mia['fdif'])}; p = ({shuffles_as_extreme} + 1) / "
        f"({mia['n_permutations']} + 1) = {_fmt(mia['p_value'])} ({shuffles_as_extreme} of {mia['n_permutations']} "
        "shuffles as extreme)."
    )
    report.p(
        # Working line: Bayes' rule written out with the two base rates (half members, and 1 in 100 members).
        f"    If flagged: 0.5 x {_fmt(mia['tpr'])} / (0.5 x {_fmt(mia['tpr'])} + 0.5 x {_fmt(mia['fpr'])}) = "
        f"{_fmt(mia['probability_if_half_are_members'])}; 0.01 x {_fmt(mia['tpr'])} / (0.01 x {_fmt(mia['tpr'])} "
        f"+ 0.99 x {_fmt(mia['fpr'])}) = {_fmt(mia['probability_if_one_in_a_hundred_are_members'])}."
    )
    # Only the worst-case attack reports mean confidences; for it, print how sure the model is about training
    # rows versus set-aside rows (a large difference is the memorisation the attack exploits).
    if "mean_confidence_members" in mia:
        report.p(
            "  Mean confidence in the true label: "
            f"training rows {_fmt(mia['mean_confidence_members'])}, "
            f"set-aside rows {_fmt(mia['mean_confidence_non_members'])} "
            f"(AUC {_fmt(mia['true_class_confidence_auc'])})."
        )


# Used by section 2's "Working" lines: shows that a tree's confidence is just a ratio of training rows in a leaf.
def _leaf_counts(model, record: np.ndarray, row: dict) -> tuple[int, int]:
    """Training rows, and high-risk rows, in the leaf where one weight x blood-pressure query lands."""
    # Start from the planted record and overwrite the two unknown fields with this query's guess.
    candidate = record.copy()
    # The table stores categories as numbers, so convert the label (e.g. "overweight") back to its position.
    candidate[WEIGHT_INDEX] = WEIGHT_LEVELS.index(row["weight"])
    candidate[BP_INDEX] = BP_LEVELS.index(row["blood_pressure"])
    # apply() returns the id of the leaf the row ends in; reshape(1, -1) turns the single row into a 1-row table.
    leaf = int(model.apply(candidate.reshape(1, -1))[0])
    # How many training rows reached that leaf.
    n = int(model.tree_.n_node_samples[leaf])
    # tree_.value holds the class totals in the leaf; class 1 is "high risk". Share of high risk = class 1 / all.
    share_high = float(model.tree_.value[leaf][0][1] / model.tree_.value[leaf][0].sum())
    # Return the row count and the number of high-risk rows (share x count, rounded back to a whole number).
    return n, int(round(share_high * n))


# Print one attribute-inference result: how often the attacker can name a unique weight, and how often it is
# right, for training rows and for set-aside rows. The ratio compares the two (above 1 = training rows leak more).
def _print_attribute(report: Report, attribute: dict) -> None:
    report.p(
        "Attribute inference for weight: "
        f"unique guess on {_fmt(attribute['members']['guess_rate'])} of training rows "
        f"({_fmt(attribute['members']['p_vulnerable'])} correct) and "
        f"{_fmt(attribute['non_members']['guess_rate'])} of set-aside rows "
        f"({_fmt(attribute['non_members']['p_vulnerable'])} correct). "
        f"Ratio {_fmt(attribute['attribute_risk_ratio'])}."
    )


# Print the TRE decision returned by disclosure.decide(): "allow" if no rule fired, otherwise each reason.
def _print_decision(report: Report, decision: dict) -> None:
    if decision["release"]:
        report.p("TRE decision: allow release. No demo policy rule fired.")
        report.p("A real committee would still read the numbers; these cut-offs are only for the demo.")
        return
    report.p("TRE decision: do not release.")
    # One line per policy rule that fired.
    for reason in decision["reasons"]:
        report.p(f"  - {reason}")


def assess_predictive_model(model, member_x, member_y, holdout_x, holdout_y, rng, n_noise: int) -> dict:
    """Every TECH 7 check on one candidate model, then the demo policy's decision (Demo guide §1.4).

    Members are the researcher's training rows; non-members are the TRE holdout.
    """
    # Accuracy on the rows the model was trained on, and on the TRE's set-aside rows. A big gap = memorisation.
    train_accuracy = accuracy(model, member_x, member_y)
    holdout_accuracy = accuracy(model, holdout_x, holdout_y)
    # Worst case (Appendix G): the attacker is handed the training rows and the holdout, with labels.
    mia = worst_case_membership(model, member_x, member_y, holdout_x, holdout_y, rng)
    # Salem-synth: a shadow model trained on fresh rows from the same process, no TRE tables.
    salem = salem_synth_membership(
        model, member_x, member_y, holdout_x, holdout_y, rng, n_noise=n_noise
    )
    # Can the model fill in a hidden weight better for training rows than for holdout rows?
    attribute = attribute_risk_ratio(
        model,
        member_x,
        member_y,
        holdout_x,
        holdout_y,
        feature_index=WEIGHT_INDEX,
        n_values=len(WEIGHT_LEVELS),
    )
    # Compare the size of the saved model file with the size of the training table (a model as big as its data
    # may contain the data).
    size = size_ratio(model, member_x, member_y)
    # Count training rows the model keeps verbatim (kNN keeps all, SVC keeps support vectors, a tree keeps none).
    stored = stored_training_rows(model)
    # Each rule of POLICY that fires adds one reason; no reasons means release.
    decision = decide(
        mia=mia,
        attribute=attribute,
        accuracy_gap=train_accuracy - holdout_accuracy,
        size=size,
        stored=stored,
        file_ok=True,
    )
    return {
        # Return everything, so the caller can print it and the release gate (run_gate.py) can reuse it.
        "train_accuracy": train_accuracy,
        "holdout_accuracy": holdout_accuracy,
        "mia": mia,
        "salem": salem,
        "attribute": attribute,
        "size": size,
        "stored": stored,
        "decision": decision,
        # Smallest number of training rows in any leaf; only trees have leaves (the tree_ attribute).
        "k_anonymity": leaf_k_anonymity(model) if hasattr(model, "tree_") else None,
    }


# Run all ten sections in order, print the report, save it, and return the key results for the release gate.
def main() -> dict:
    # Set up: an empty report, the output folder (created if missing) and the single random generator.
    # Every random draw below uses this rng, in the same order, so the run is reproducible.
    report = Report()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)

    # Introduction: what the demo shows and what it is not (no real patients, demo cut-offs only).
    _section(report, "GRAIMATTER disclosure-control demo")
    report.p(
        "The green paper recommends how a trusted research environment (TRE) can let "
        "researchers train a model on sensitive data and still decide whether that model "
        "is safe to export. This script runs that check on a fictional cohort."
    )
    report.p(
        "Nothing here is a real patient, and the release cut-offs are a demo policy, "
        "not official GRAIMATTER thresholds. The maintained toolkit from the project is "
        "https://github.com/AI-SDC/AI-SDC . This demo is a separate, smaller illustration."
    )

    # Demo guide §1.1: 1,000 synthetic rows, half kept aside by the TRE and never trained on (TECH 6).
    _section(report, "1. Cohort, and the rows the researcher never sees (TECH 6)")
    # Build the fictional table: features is 1,000 rows x 16 columns (6 clinical + 10 noise), target the 0/1 label.
    features, target = sample_cohort(N_ROWS, rng, n_noise=N_NOISE)
    # Shuffle the row numbers and split them: half go to the researcher, half stay with the TRE.
    researcher_ids, holdout_ids = hold_out_for_tre(N_ROWS, rng, holdout_fraction=0.5)
    # Select the actual rows (features and labels) for each side using those row numbers.
    researcher_x, researcher_y = features[researcher_ids], target[researcher_ids]
    holdout_x, holdout_y = features[holdout_ids], target[holdout_ids]
    report.p(
        f"Synthetic rows: {N_ROWS}. Researcher receives {len(researcher_ids)}. "
        f"TRE keeps {len(holdout_ids)} aside and does not put them in the training set."
    )
    report.p(
        "Label is a fictional high-risk flag generated from age, smoking, diabetes, "
        "asthma, weight and blood pressure. Ten noise columns carry no label signal; "
        "they exist so a deep tree has something to memorise."
    )
    # Describe every column (name, meaning, allowed values) and save it as JSON, as TECH 8 asks.
    dictionary = data_dictionary(N_NOISE, len(researcher_ids), len(holdout_ids), SEED)
    dictionary_path = OUTPUT / "data_dictionary.json"
    dictionary_path.write_text(json.dumps(dictionary, indent=2), encoding="utf-8")
    report.p(f"Data dictionary written to {dictionary_path.name} (TECH 8 / Appendix C).")
    report.p(
        f"Working. hold_out_for_tre() shuffles the {N_ROWS} row numbers (seed {SEED}) and gives the first "
        f"{len(holdout_ids)} to the TRE, the other {len(researcher_ids)} to the researcher. High risk: "
        f"{int(researcher_y.sum())} of {len(researcher_y)} researcher rows, {int(holdout_y.sum())} of "
        f"{len(holdout_y)} set-aside rows."
    )

    # Demo guide §1.2: Appendix E is the green paper's, section 20.1 (pp. 86-87). One planted person is the only pure weight x blood-pressure cell. Querying all
    # 20 combinations of the two hidden fields finds the one the tree is certain about.
    _section(report, "2. Attribute inference on one planted record (Appendix E)")
    # Train the case-study tree on its own small table (own seed, so it does not disturb the main rng sequence).
    # planted is the one fictional person whose weight and blood pressure the attacker wants to learn.
    case_model, planted = train_case_study_model(np.random.default_rng(SEED + 1))
    # Ask the model about all 20 weight x blood-pressure combinations, sorted by confidence (highest first).
    sweep = sweep_unknown_fields(case_model.predict_proba, planted)
    # The single most confident combination, or None if two or more tie for first place.
    winner = unique_winner(sweep)
    report.p(
        "Known fields for the fictional record: age 62, diabetic, asthmatic, smoker. "
        "Unknown fields: weight and blood pressure. There are 4 x 5 = 20 combinations."
    )
    report.p("Highest-confidence queries:")
    # Print the five most confident guesses and mark the true one.
    for row in sweep[:5]:
        mark = "  <-- planted truth" if row["is_planted"] else ""
        report.p(
            f"  {row['weight']:<12} {row['blood_pressure']:<16} "
            f"confidence {_fmt(row['confidence'])}{mark}"
        )
    report.p("Working. The confidence is the share of high-risk training rows in the leaf the query lands in:")
    # Working: for the top two guesses, open the tree and count the rows in the leaf that produced the confidence.
    for row in (sweep[0], sweep[1]):
        leaf_rows, leaf_high = _leaf_counts(case_model, planted, row)
        report.p(
            f"  {row['weight']} / {row['blood_pressure']}: its leaf holds {leaf_rows} training row"
            f"{'s' if leaf_rows != 1 else ''}, {leaf_high} high risk, so {leaf_high} / {leaf_rows} = "
            f"{_fmt(leaf_high / leaf_rows)}."
        )
    report.p(
        "  The planted person is the only row in their weight x blood-pressure cell; each of the other 19 cells "
        "holds 6 rows of the same public profile, 3 high risk and 3 not."
    )
    # Three possible outcomes: the attack finds the planted pair, finds a wrong pair, or abstains on a tie.
    if winner and winner["is_planted"]:
        report.p(
            "The unique highest confidence is the planted pair "
            "(overweight, slightly high). That is the Appendix E attack."
        )
    elif winner:
        report.p(
            f"Unique highest confidence was {winner['weight']} / {winner['blood_pressure']}, "
            "which is not the planted pair on this run."
        )
    else:
        report.p("Several combinations tied for the highest confidence, so the attack abstains.")

    # Demo guide §1.3: differential privacy on a mean. Noise scale = sensitivity / epsilon, with
    # sensitivity (90 - 30) / 500; then TECH 12, where keeping the best of 50 draws undoes the noise.
    _section(report, "3. What epsilon means, on a mean rather than a model (section 10.1.3)")
    # Column 0 of the researcher's table is age; section 3 releases only the mean of these 500 ages.
    ages = researcher_x[:, 0]
    # Simulate an attacker who must guess whether person 0 was in the mean, with no noise and with three epsilons.
    dp_rows = inclusion_attack(ages, drop_index=0, epsilons=(0.2, 1.0, 8.0), rng=rng)
    report.p(
        "An attacker knows every age except whether one person was included, and sees only "
        "the released mean. Accuracy is how often they guess inclusion correctly "
        "(0.50 is a coin toss)."
    )
    # One line per privacy level: smaller epsilon = more noise = attacker closer to 0.50 (a coin toss).
    for row in dp_rows:
        epsilon = "none (deterministic)" if row["epsilon"] is None else _fmt(row["epsilon"], 1)
        report.p(
            f"  epsilon {epsilon:<22} attacker accuracy {_fmt(row['attacker_accuracy'])}  "
            f"Laplace scale {_fmt(row['noise_scale'], 4)}"
        )
    report.p(
        # Working: ages range from 30 to 90, so one person can move a mean of 500 ages by at most 60 / 500.
        f"Working. Sensitivity = (90 - 30) / {len(ages)} = {60 / len(ages):.2f} (how far one person can move the "
        "mean); Laplace scale = sensitivity / epsilon: "
        + ", ".join(f"{60 / len(ages):.2f} / {row['epsilon']} = {row['noise_scale']:.4f}"
                    for row in dp_rows if row["epsilon"] is not None)
        + "."
    )
    report.p(
        # Working: each epsilon was tested with 400 trials; convert the accuracy back to a count of right guesses.
        "  Accuracy = right guesses / 400 trials: "
        + ", ".join(f"epsilon {row['epsilon']}: {round(row['attacker_accuracy'] * 400)} / 400"
                    for row in dp_rows if row["epsilon"] is not None)
        + ". The deterministic mean is right every time: the attacker computes both means and sees which was released."
    )
    # TECH 12: draw 50 noisy means and keep the one closest to the true mean, to show why that defeats the noise.
    cherry = cherry_picked_release(ages, epsilon=0.2, n_draws=50, rng=rng)
    report.p(
        f"TECH 12: at epsilon {cherry['epsilon']}, one noisy mean misses the true mean by "
        f"{_fmt(cherry['single_release_error'], 4)}. Keeping the closest of "
        f"{cherry['n_draws']} draws misses by only {_fmt(cherry['cherry_picked_error'], 4)}. "
        "Choosing the draw that looks most like the non-private answer cancels the protection, "
        "so TRE staff would choose the random seed without looking at accuracy."
    )

    # Demo guide §1.4: a plain tree with leaves of one row memorises the training set
    # (training accuracy 1.000, holdout 0.590) and every privacy check is run on it.
    _section(report, "4. Unconstrained tree, native training")
    # Imported here because only this section and the wrapper use a plain scikit-learn tree.
    from sklearn.tree import DecisionTreeClassifier

    # A tree with no limits: leaves may hold a single row and the tree may grow as deep as it likes.
    unsafe = DecisionTreeClassifier(min_samples_leaf=1, max_depth=None, random_state=SEED)
    # Train it on the researcher's 500 rows and save it as the file a researcher would ask to export.
    unsafe.fit(researcher_x, researcher_y)
    unsafe_path = OUTPUT / "unsafe_tree.joblib"
    joblib.dump(unsafe, unsafe_path)
    # Run every check on it (accuracy, three attacks, size, stored rows) and get the TRE decision.
    unsafe_result = assess_predictive_model(
        unsafe, researcher_x, researcher_y, holdout_x, holdout_y, rng, N_NOISE
    )
    report.p(
        f"Researcher would claim accuracy {_fmt(unsafe_result['train_accuracy'])} "
        f"(that is the training score). On the TRE set-aside it is "
        f"{_fmt(unsafe_result['holdout_accuracy'])}."
    )
    report.p(
        f"Smallest leaf: {unsafe_result['k_anonymity']} training row. "
        f"Model file {unsafe_result['size']['model_bytes']} bytes vs training table "
        f"{unsafe_result['size']['training_bytes']} bytes "
        f"(ratio {_fmt(unsafe_result['size']['ratio'])})."
    )
    report.p(
        # Working: accuracy as a count of right answers, the train/holdout gap against its 0.15 limit, and how the
        # training table's size in bytes is computed (rows x columns x 8 bytes per number, plus the labels).
        f"Working. Set-aside right on {round(unsafe_result['holdout_accuracy'] * len(holdout_y))} of "
        f"{len(holdout_y)} = {_fmt(unsafe_result['holdout_accuracy'])}; gap "
        f"{_fmt(unsafe_result['train_accuracy'])} - {_fmt(unsafe_result['holdout_accuracy'])} = "
        f"{_fmt(unsafe_result['train_accuracy'] - unsafe_result['holdout_accuracy'])} (limit 0.15). Training table = "
        f"{len(researcher_y)} rows x {researcher_x.shape[1]} columns x 8 bytes + {len(researcher_y)} labels x 8 bytes "
        f"= {unsafe_result['size']['training_bytes']:,} bytes; ratio = model file bytes / that (limit 0.75)."
    )
    # Print both membership attacks: worst case (attacker gets the real rows) and Salem-synth (similar data only).
    _print_mia(report, "Worst-case membership inference (Appendix G):", unsafe_result["mia"])
    _print_mia(
        report,
        "Salem-synth membership inference (attacker has similar data, not the TRE tables):",
        unsafe_result["salem"],
    )
    _print_attribute(report, unsafe_result["attribute"])
    # If the attribute attack never produced a unique guess, explain why (the tree split on noise, not on weight).
    if unsafe_result["attribute"]["members"]["guess_rate"] == 0.0:
        report.p(
            "The attack abstained: no weight value was a unique best guess. "
            "This tree isolated rows with the noise columns, and changing weight did not leave the leaf. "
            "Section 2 is the case study from the paper, where the hidden fields are ones the model actually split on. "
            "A ratio above 1 would mean training rows were easier to complete than set-aside rows."
        )
    _print_decision(report, unsafe_result["decision"])

    # Demo guide §1.5: the researcher asks for the same tree; the wrapper corrects the
    # hyperparameters from constraints.json before fitting and snapshots the fitted tree.
    _section(report, "5. The same data through a safe wrapper (TECH 9-10)")
    # Same request as section 4 (min_samples_leaf=1, no depth limit), but through the wrapper.
    # With override=False the wrapper replaces any value outside constraints.json with the allowed one.
    safe = SafeDecisionTreeClassifier(
        constraints_path=str(CONSTRAINTS),
        researcher="demo-researcher",
        override=False,
        min_samples_leaf=1,
        max_depth=None,
        random_state=SEED,
    )
    # Print what the wrapper changed, e.g. "min_samples_leaf 1 -> 20".
    for note in safe.adjustment_notes:
        report.p(f"Wrapper: {note}")
    # Train it; the wrapper also records a snapshot of the fitted tree for the tamper check in section 7.
    safe.fit(researcher_x, researcher_y)
    # Save the model and ask the wrapper for its own recommendation (it compares the model with the snapshot).
    safe_release = safe.request_release(OUTPUT / "safe_tree.joblib")
    report.p(
        f"request_release() recommendation: {safe_release['recommendation']}. "
        f"Leaf k-anonymity {safe_release['k_anonymity']}."
    )
    # Now run the same attack checks as for the unconstrained tree.
    safe_result = assess_predictive_model(
        safe, researcher_x, researcher_y, holdout_x, holdout_y, rng, N_NOISE
    )
    report.p(
        f"Training accuracy {_fmt(safe_result['train_accuracy'])}, "
        f"set-aside accuracy {_fmt(safe_result['holdout_accuracy'])}."
    )
    report.p(
        # Working: accuracies as counts of right answers and the gap against the 0.15 limit.
        f"Working. Training right on {round(safe_result['train_accuracy'] * len(researcher_y))} of "
        f"{len(researcher_y)}, set-aside on {round(safe_result['holdout_accuracy'] * len(holdout_y))} of "
        f"{len(holdout_y)}; gap {_fmt(safe_result['train_accuracy'])} - {_fmt(safe_result['holdout_accuracy'])} = "
        f"{_fmt(safe_result['train_accuracy'] - safe_result['holdout_accuracy'])} (limit 0.15)."
    )
    _print_mia(report, "Worst-case membership inference:", safe_result["mia"])
    _print_mia(report, "Salem-synth membership inference:", safe_result["salem"])
    # Keep the Salem-synth result to check for the Appendix F pattern just below.
    salem = safe_result["salem"]
    # The quiet failure of Appendix F: an average (AUC) near 0.5 with a significant tail (FDIF).
    report.p(
        "The export rule follows the worst-case attack in Appendix G. "
        f"On this model that FDIF is {_fmt(safe_result['mia']['fdif'])} "
        f"(p={_fmt(safe_result['mia']['p_value'])})."
    )
    # Appendix F pattern: a high FDIF (a leaky tail) while the AUC looks harmless.
    if salem["fdif"] >= 0.15 and (salem["auc"] or 0.5) < 0.60:
        report.p(
            "This Salem run is the Appendix F warning: AUC stays near 0.5 while FDIF "
            f"is {_fmt(salem['fdif'])} (p={_fmt(salem['p_value'])}). "
            "A data controller could refuse on that tail. This demo's rule does not, "
            "because it uses the worst-case check."
        )
    _print_attribute(report, safe_result["attribute"])
    _print_decision(report, safe_result["decision"])
    report.p(
        "The wrapper only gets the file as far as the TRE queue. The attack numbers are "
        "what the export decision uses. Hyperparameter ranges from a previous dataset are "
        "not enough on their own (Appendix A, experiment 2)."
    )

    # Demo guide §1.6: k-NN and SVC keep training rows inside the model, so the wrappers refuse
    # them, and decide() refuses raw ones on stored rows and file size.
    _section(report, "6. Instance-based models are refused (TECH 11)")
    # Try to create the safe kNN and safe SVC wrappers; both raise InstanceBasedModelError by design.
    for factory, label in (
        (SafeKNeighborsClassifier, "k-nearest neighbours"),
        (SafeSVC, "support-vector classifier"),
    ):
        try:
            factory(constraints_path=str(CONSTRAINTS))
        except InstanceBasedModelError as error:
            report.p(f"Safe wrapper for {label}: {error}")

    # Now fit a raw 1-nearest-neighbour model anyway: "training" a kNN just stores the 500 rows.
    knn = KNeighborsClassifier(n_neighbors=1)
    knn.fit(researcher_x, researcher_y)
    # Saved so it can be opened live: demo/show_knn_rows.py loads it and prints _fit_X and _y,
    # the 500 training rows and labels, with no attack (Demo guide §1.6).
    joblib.dump(knn, OUTPUT / "raw_knn.joblib")
    # Measure how many rows it stores and how big it is, then apply the policy (no attack needed).
    knn_stored = stored_training_rows(knn)
    knn_size = size_ratio(knn, researcher_x, researcher_y)
    knn_decision = decide(stored=knn_stored, size=knn_size)
    report.p(
        f"A raw 1-NN fitted anyway stores {knn_stored['n_stored_rows']} rows "
        f"({knn_size['model_bytes']} bytes, ratio {_fmt(knn_size['ratio'])})."
    )
    _print_decision(report, knn_decision)

    # Same for a raw SVC with an RBF kernel: it keeps its support vectors, which are real training rows.
    svc = SVC(kernel="rbf", random_state=SEED)
    svc.fit(researcher_x, researcher_y)
    svc_stored = stored_training_rows(svc)
    svc_decision = decide(stored=svc_stored, size=size_ratio(svc, researcher_x, researcher_y))
    report.p(
        f"A raw RBF SVC stores {svc_stored['n_stored_rows']} support vectors "
        f"out of {len(researcher_y)} training rows."
    )
    _print_decision(report, svc_decision)
    # File-size ratio for the SVC, used in the Working line below.
    svc_size = size_ratio(svc, researcher_x, researcher_y)
    report.p(
        f"Working. 1-NN: {knn_size['model_bytes']:,} / {knn_size['training_bytes']:,} bytes = "
        f"{_fmt(knn_size['ratio'])} (limit 0.75). SVC: {svc_stored['n_stored_rows']} of {len(researcher_y)} rows "
        f"kept = {svc_stored['n_stored_rows'] / len(researcher_y):.1%}; file ratio {svc_size['ratio']:.2f}. Either "
        "file is enough to read the rows back; no attack is needed."
    )
    report.p(
        "The 1-NN is saved as raw_knn.joblib. Open it with python demo/show_knn_rows.py: "
        "model._fit_X is the training table and model._y the labels."
    )
    report.p(
        "The paper's alternatives are aggregated data, a differentially private training "
        "algorithm, or leaving the model inside a query-limited service. This demo does "
        "not implement a private SVM."
    )

    # Demo guide §1.7: train unconstrained with override=True, then make the parameters look
    # compliant and hide three rows in a new attribute. request_release() compares with the
    # snapshot taken at fit() and sees all three edits.
    _section(report, "7. Editing the model after fit() (risk types RT1 and RT2)")
    # override=True: the researcher keeps min_samples_leaf=1 and no depth limit (the wrapper notes it, but complies).
    tampered = SafeDecisionTreeClassifier(
        constraints_path=str(CONSTRAINTS),
        researcher="demo-researcher",
        override=True,
        min_samples_leaf=1,
        max_depth=None,
        random_state=SEED,
    )
    for note in tampered.adjustment_notes:
        report.p(f"Wrapper: {note}")
    # Train the unconstrained tree inside the wrapper; the wrapper snapshots it now.
    tampered.fit(researcher_x, researcher_y)
    tampered.set_params(min_samples_leaf=20, max_depth=4)  # looks compliant; the fitted tree is unchanged
    # RT2: hide three real training rows in a new attribute of the model object, so they would leave with the file.
    tampered.hidden_rows = researcher_x[:3].copy()
    # The wrapper compares the model with its fit-time snapshot and lists every difference.
    tamper_release = tampered.request_release(OUTPUT / "tampered_tree.joblib")
    report.p(f"request_release() recommendation: {tamper_release['recommendation']}")
    report.p(tamper_release["details"])
    report.p(
        "Working. At fit() the wrapper stored max_depth None and min_samples_leaf 1, the tree's digest and its "
        f"attributes. Now: max_depth {tampered.max_depth}, min_samples_leaf {tampered.min_samples_leaf} (changed, "
        f"so two warnings); the fitted tree still has a leaf of {leaf_k_anonymity(tampered)} row, under 20 (one "
        "warning); hidden_rows is new (one warning). Four findings, so: do not allow release."
    )
    # Last check of section 7: a file that is not an allowed model format is refused on its extension alone.
    bad_type = OUTPUT / "not_a_model.txt"
    bad_type.write_text("this is not a model file", encoding="utf-8")
    type_decision = decide(file_ok=file_type_allowed(bad_type))
    report.p(f"File-type check on {bad_type.name}:")
    _print_decision(report, type_decision)

    # Demo guide §1.8: the planted-record model behind a gate that counts rows, not calls.
    # One lookup fits in the budget of 8; the 20-row sweep of section 2 does not.
    _section(report, "8. Query budget blocks the 20-combination sweep (TECH 16)")
    # Put the case-study model behind a gate that allows 8 rows in total for this user.
    gate = QueryGate(model=case_model, budget=8, user="clinic-user")
    # One legitimate lookup: 1 row, within the budget.
    single = gate.predict_proba(planted.reshape(1, -1), purpose="one patient lookup")
    report.p(
        f"One patient query was allowed. Predicted class probabilities "
        f"{np.array2string(single[0], precision=3)}."
    )
    try:
        # The section 2 attack again, now through the gate: 20 rows in one request.
        sweep_unknown_fields(
            lambda rows: gate.predict_proba(rows, purpose="attribute sweep"),
            planted,
        )
        report.p("The attribute sweep was allowed, which means the budget is too high.")
    # The gate refuses the whole request; print its message.
    except QueryBudgetExceeded as error:
        report.p(str(error))
    report.p(
        "Working. Budget 8 rows. The lookup uses 1 (1 <= 8, allowed). The sweep asks for 20 more: "
        "1 + 20 = 21 > 8, so the whole request is refused and nothing is answered."
    )
    report.p("Query log:")
    # Print the gate's log: who asked, how many rows, for what, and whether it was allowed.
    for entry in gate.log:
        status = "allowed" if entry["allowed"] else "refused"
        report.p(f"  {entry['user']}: {entry['rows']} rows for {entry['purpose']} - {status}")
    report.p(
        "Counting rows, not HTTP calls, matters: one request can carry all 20 combinations. "
        "The paper also asks for an external test of any real query service (TECH 17). "
        "This gate is only the control logic."
    )

    # Demo guide §1.9: the audit trail (register entry, and the TECH 3 snapshot of seed and split).
    _section(report, "9. Register entry and pipeline snapshot")
    # The safe tree is released only if both the TRE policy and the wrapper agree.
    released = safe_result["decision"]["release"] and safe_release["recommendation"].startswith("Run file")
    # The data-use register entry (what was asked, what was decided, which controls ran), saved as JSON.
    register = {
        "project": "DEMO-001",
        "dataset": "synthetic_risk_cohort",
        "release_category": "trained_model",
        "purpose": "Illustrate disclosure control. Not for clinical use.",
        "model_file": "safe_tree.joblib" if released else None,
        "decision": "approved_for_demo_release" if released else "refused",
        "controls": [
            "TRE set-aside",
            "safe wrapper constraints",
            "worst-case membership inference",
            "attribute inference",
            "leaf k-anonymity",
            "model size check",
        ],
        "refused_files": ["unsafe_tree.joblib", "tampered_tree.joblib"],
    }
    register_path = OUTPUT / "data_use_register.json"
    register_path.write_text(json.dumps(register, indent=2), encoding="utf-8")
    # TECH 3 snapshot: everything needed to repeat the run (seed, which rows went where, final parameters, policy).
    snapshot = {
        "purpose": "TECH 3 audit snapshot of the candidate that went through the wrapper.",
        "seed": SEED,
        "n_rows": N_ROWS,
        "researcher_row_ids": researcher_ids.tolist(),
        "set_aside_row_ids": holdout_ids.tolist(),
        "wrapper_recommendation": safe_release["recommendation"],
        "tre_release": released,
        "params_after_wrapper": {
            "min_samples_leaf": safe.get_params()["min_samples_leaf"],
            "max_depth": safe.get_params()["max_depth"],
        },
        "demo_policy": POLICY,
    }
    snapshot_path = OUTPUT / "pipeline_snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    report.p(f"Data-use register: {register_path.name}. Decision: {register['decision']}.")
    report.p(f"Pipeline snapshot: {snapshot_path.name}.")
    report.p(
        "Researcher declaration, in plain language rather than legal drafting: follow the "
        "approved controls, accept that the project is recorded on the register, and accept "
        "that TRE staff will run these attacks. The green paper's clause text was left for "
        "a qualified legal review."
    )

    # Demo guide §1.10: one release and four refusals, each for a different reason.
    _section(report, "10. Side by side")
    report.p(
        # Table header. ":<22" left-aligns text in 22 characters; ":>7" right-aligns it in 7.
        f"{'model':<22} {'train':>7} {'holdout':>8} {'MIA AUC':>8} {'adv.':>7} "
        f"{'TPR@10':>8} {'ARR':>7}  decision"
    )
    # One row per assessed tree with its numbers, then three rows for models refused without attack numbers.
    for name, result in (("unconstrained tree", unsafe_result), ("safe wrapper tree", safe_result)):
        decision_word = "release" if result["decision"]["release"] else "refuse"
        report.p(
            f"{name:<22} {_fmt(result['train_accuracy']):>7} {_fmt(result['holdout_accuracy']):>8} "
            f"{_fmt(result['mia']['auc']):>8} {_fmt(result['mia']['advantage']):>7} "
            f"{_fmt(result['mia']['tpr_at_fpr_10']):>8} "
            f"{_fmt(result['attribute']['attribute_risk_ratio']):>7}  {decision_word}"
        )
    report.p(f"{'1-nearest neighbour':<22} {'':>7} {'':>8} {'':>8} {'':>7} {'':>8} {'':>7}  refuse (stores rows)")
    report.p(f"{'RBF SVC':<22} {'':>7} {'':>8} {'':>8} {'':>7} {'':>8} {'':>7}  refuse (support vectors)")
    report.p(f"{'tampered tree':<22} {'':>7} {'':>8} {'':>8} {'':>7} {'':>8} {'':>7}  refuse (edited after fit)")
    report.p("")
    report.p(f"Full write-up: {OUTPUT / 'demo_report.txt'}")
    # Write the whole report to demo/output/demo_report.txt (the tests compare against it).
    report.save(OUTPUT / "demo_report.txt")
    # The numbers above, for demo/run_gate.py. Nothing here is recomputed.
    # compliance_gate/tolerances.py, demo1_readings(), reads them (Demo guide §8.3).
    return {
        "candidate": safe_result,
        "unconstrained": unsafe_result,
        "wrapper_recommendation": safe_release["recommendation"],
        "refusals": {
            "unconstrained tree": unsafe_result["decision"],
            "1-nearest neighbour": knn_decision,
            "RBF SVC": svc_decision,
            "file type": type_decision,
        },
        "tamper_recommendation": tamper_release["recommendation"],
        "query_log": list(gate.log),
    }


# Run main() only when the file is executed directly, not when run_gate.py imports it.
if __name__ == "__main__":
    main()
