"""Attack metrics from Appendix F.

Average metrics such as AUC can miss a model that is only disclosive in the tails.
FDIF and true-positive rate at a low false-positive rate are there for that reason
(TECH 7.7).

What each printed number means: Demo guide §0.5 (docs/guide/Demo_Guide_EN.md).
"""

from __future__ import annotations

import numpy as np
from sklearn.metrics import roc_auc_score


# Turn the attack's scores into yes/no calls (score >= threshold means "member") and count the four outcomes.
def classification_counts(y_true: np.ndarray, scores: np.ndarray, threshold: float = 0.5) -> dict:
    # predicted[i] is True when the attack says row i was a training row; y_true[i] is the real answer.
    predicted = scores >= threshold
    y_true = y_true.astype(bool)
    # The four boxes of a confusion table: caught members, missed members, false alarms, correct rejections.
    true_positive = int(np.sum(predicted & y_true))
    false_negative = int(np.sum(~predicted & y_true))
    false_positive = int(np.sum(predicted & ~y_true))
    true_negative = int(np.sum(~predicted & ~y_true))

    # A safe division: returns 0.0 instead of crashing when the denominator is 0.
    def _rate(numerator: int, denominator: int) -> float:
        return float(numerator / denominator) if denominator else 0.0

    # TPR = share of real members the attack catches; FPR = share of non-members it wrongly flags.
    true_positive_rate = _rate(true_positive, true_positive + false_negative)
    false_positive_rate = _rate(false_positive, false_positive + true_negative)
    return {
        "tpr": true_positive_rate,
        "fpr": false_positive_rate,
        # tnr: share of non-members correctly cleared; far: share of "member" calls that were wrong;
        # advantage: how much better than chance the attack is (0 = no better, 1 = perfect).
        "tnr": _rate(true_negative, true_negative + false_positive),
        "far": _rate(false_positive, true_positive + false_positive),
        "accuracy": _rate(true_positive + true_negative, len(y_true)),
        "advantage": abs(true_positive_rate - false_positive_rate),
    }


def membership_probability(base_rate: float, true_positive_rate: float, false_positive_rate: float) -> float:
    """Appendix F: P(row really was in training | attacker says it was).

    `base_rate` is A, the proportion of the attacker's candidate rows that are members.
    """
    # Bayes' rule: P(member | flagged) = A x TPR / (A x TPR + (1 - A) x FPR). This is the denominator.
    denominator = base_rate * true_positive_rate + (1.0 - base_rate) * false_positive_rate
    if denominator == 0.0:
        return 0.0
    return float((base_rate * true_positive_rate) / denominator)


# AUC from scikit-learn. It needs both members and non-members in y_true; otherwise there is no AUC (None).
def roc_auc(y_true: np.ndarray, scores: np.ndarray) -> float | None:
    if len(np.unique(y_true)) < 2:
        return None
    try:
        return float(roc_auc_score(y_true, scores))
    except ValueError:
        return None


def true_positive_rate_at_false_positive_rate(
    y_true: np.ndarray, scores: np.ndarray, max_false_positive_rate: float = 0.10
) -> float:
    """Highest true-positive rate whose false-positive rate is still within the cap."""
    # Count members (1) and non-members (0); with none of either, the metric is not defined, so return 0.
    y_true = np.asarray(y_true).astype(int)
    n_positive = int(np.sum(y_true == 1))
    n_negative = int(np.sum(y_true == 0))
    if n_positive == 0 or n_negative == 0:
        return 0.0

    # Walk from the highest score down; stop once the false-positive rate passes the cap.
    # Sort rows from highest score to lowest. "mergesort" is stable: equal scores keep their original order.
    order = np.argsort(-np.asarray(scores), kind="mergesort")
    ranked = y_true[order]
    true_positive = 0
    false_positive = 0
    best = 0.0
    # Treat each step down the list as a stricter-to-looser threshold: every row above it is "flagged".
    for label in ranked:
        if label == 1:
            true_positive += 1
        else:
            false_positive += 1
        false_positive_rate = false_positive / n_negative
        # While false alarms are within the cap, remember the best catch rate so far (1e-12 absorbs rounding error).
        if false_positive_rate <= max_false_positive_rate + 1e-12:
            best = max(best, true_positive / n_positive)
        elif false_positive > 0:
            break
    return float(best)


def frequency_difference(
    y_true: np.ndarray,
    scores: np.ndarray,
    tail: float = 0.10,
    n_permutations: int = 300,
    rng: np.random.Generator | None = None,
) -> dict:
    """FDIF: member-prevalence in the top tail minus member-prevalence in the bottom tail.

    A permutation p-value asks how often a random score would look at least this extreme.
    """
    y_true = np.asarray(y_true).astype(float)
    scores = np.asarray(scores).astype(float)
    # tail_count = number of rows in each tail (10% of all rows, at least 1).
    n_rows = len(y_true)
    tail_count = max(1, int(round(tail * n_rows)))
    # Rank rows by score; ranked[i] is 1 if the i-th highest-scoring row is a member.
    order = np.argsort(-scores, kind="mergesort")
    ranked = y_true[order]
    # FDIF = (share of members among the top scores) - (share of members among the bottom scores).
    observed = float(ranked[:tail_count].mean() - ranked[-tail_count:].mean())

    # Shuffle the member labels: how often does a score unrelated to membership look as extreme?
    # Use the caller's generator so the demo stays reproducible; a fixed seed otherwise.
    generator = rng if rng is not None else np.random.default_rng(0)
    as_extreme = 0
    # Each round: shuffle who is a member, keep the same score order, and recompute FDIF.
    # If shuffled labels often give an FDIF as high as the real one, the real one could be luck.
    for _ in range(n_permutations):
        shuffled = generator.permutation(y_true)[order]
        statistic = float(shuffled[:tail_count].mean() - shuffled[-tail_count:].mean())
        if statistic >= observed - 1e-15:
            as_extreme += 1
    # The "+1" on both sides is the standard correction so the p-value is never exactly 0.
    p_value = (as_extreme + 1) / (n_permutations + 1)
    return {
        "fdif": observed,
        "p_value": float(p_value),
        "tail": tail,
        "n_permutations": n_permutations,
    }


def working_counts(y_true: np.ndarray, scores: np.ndarray, threshold: float = 0.5, tail: float = 0.10,
                   max_false_positive_rate: float = 0.10) -> dict:
    """The counts behind every printed metric, so the report can show its working (Demo guide §1.4).

    Uses no random numbers, so adding it changes none of the demo's draws.
    """
    # Split the scores into members' scores and non-members' scores, and mark which rows pass the threshold.
    y = np.asarray(y_true).astype(int)
    s = np.asarray(scores).astype(float)
    members, others = s[y == 1], s[y == 0]
    flagged = s >= threshold
    # AUC as a count: every member against every non-member; a tie counts as half a win.
    wins = int(sum(np.sum(m > others) for m in members))
    ties = int(sum(np.sum(m == others) for m in members))
    # The tail of FDIF: the top and bottom `tail` share of all scored rows, in the same stable order.
    order = np.argsort(-s, kind="mergesort")
    ranked = y[order]
    tail_count = max(1, int(round(tail * len(y))))
    # TPR at 10% FPR: walk down the ranked rows and keep the best point before false alarms pass the cap.
    tp = fp = best_tp = best_fp = 0
    for label in ranked:
        tp, fp = tp + (label == 1), fp + (label == 0)
        if fp / max(1, len(others)) <= max_false_positive_rate + 1e-12:
            if tp > best_tp:
                best_tp, best_fp = tp, fp
        elif fp > 0:
            break
    return {
        # Every count printed in the "Working." lines of the report.
        "members": int(len(members)),
        "non_members": int(len(others)),
        "members_flagged": int(np.sum(flagged & (y == 1))),
        "non_members_flagged": int(np.sum(flagged & (y == 0))),
        "pairs": int(len(members) * len(others)),
        "pairs_member_higher": wins,
        "pairs_tied": ties,
        "tail_count": tail_count,
        "top_tail_members": int(ranked[:tail_count].sum()),
        "bottom_tail_members": int(ranked[-tail_count:].sum()),
        "tail_walk_members": best_tp,
        "tail_walk_false_alarms": best_fp,
        "false_alarms_allowed": int(np.floor(max_false_positive_rate * len(others) + 1e-9)),
    }


# Run every metric on one attack's scores and return them in one dict; this is what the report prints.
def summarise_attack_scores(
    y_true: np.ndarray,
    scores: np.ndarray,
    rng: np.random.Generator,
    threshold: float = 0.5,
) -> dict:
    # Threshold counts (TPR, FPR, advantage), AUC, the low-FPR tail and FDIF with its p-value.
    counts = classification_counts(y_true, scores, threshold=threshold)
    auc = roc_auc(y_true, scores)
    tail = true_positive_rate_at_false_positive_rate(y_true, scores, max_false_positive_rate=0.10)
    fdif = frequency_difference(y_true, scores, rng=rng)
    return {
        "auc": auc,
        "tpr_at_fpr_10": tail,
        **counts,
        **fdif,
        # What a "member" call is worth when half of the candidates are members, and when only 1 in 100 are.
        "probability_if_half_are_members": membership_probability(0.5, counts["tpr"], counts["fpr"]),
        "probability_if_one_in_a_hundred_are_members": membership_probability(
            0.01, counts["tpr"], counts["fpr"]
        ),
        "counts": working_counts(y_true, scores, threshold=threshold),
    }
