"""Synthetic cohort. No real patients.

The columns, the label and why it is noisy: Demo guide §0.3 (docs/guide/Demo_Guide_EN.md).
"""

from __future__ import annotations

import numpy as np

# The categories of the two "hidden" fields. The table stores the position (0, 1, 2...) instead of the word,
# so "overweight" is stored as 2 and "slightly high" blood pressure as 1.
WEIGHT_LEVELS = ("underweight", "normal", "overweight", "obese")
BP_LEVELS = ("low", "slightly high", "high", "very high", "extremely high")
# The six clinical columns, in the order they appear in the table (columns 0 to 5). TARGET_NAME is the label.
CLINICAL = ("age", "diabetes", "asthma", "weight", "blood_pressure", "smoker")
TARGET_NAME = "high_risk"


# All column names: the six clinical ones, then noise_0, noise_1, ... for the noise columns.
def feature_names(n_noise: int) -> list[str]:
    return list(CLINICAL) + [f"noise_{i}" for i in range(n_noise)]


def sample_cohort(n: int, rng: np.random.Generator, n_noise: int = 10) -> tuple[np.ndarray, np.ndarray]:
    """Draw a fictional risk cohort from a known logistic process plus noise columns.

    The noise columns are irrelevant to the label. An unconstrained tree can use them
    to memorise individual rows. A depth-limited tree cannot.
    """
    # Draw each column independently. rng.integers(a, b, n) gives n whole numbers from a up to b - 1:
    # age 30-89, yes/no fields 0 or 1, weight 0-3, blood pressure 0-4.
    age = rng.integers(30, 90, n)
    diabetes = rng.integers(0, 2, n)
    asthma = rng.integers(0, 2, n)
    weight = rng.integers(0, len(WEIGHT_LEVELS), n)
    blood_pressure = rng.integers(0, len(BP_LEVELS), n)
    smoker = rng.integers(0, 2, n)
    # Noise columns: random numbers around 0 (standard normal). They play no part in the label below.
    noise = rng.normal(0.0, 1.0, size=(n, n_noise))

    # The label is a weighted coin toss, not a rule: two identical rows can disagree, so no
    # model gets much above 0.64 accuracy, and 1.000 on training rows means memorisation.

    # Glue the columns side by side into one table (n rows x 16 columns) of floating-point numbers.
    features = np.column_stack(
        [age, diabetes, asthma, weight, blood_pressure, smoker, noise]
    ).astype(float)
    # For each person, flip a coin whose chance of "1" (high risk) is risk_probability(); the result is the label.
    target = rng.binomial(1, risk_probability(features))
    return features, target.astype(int)


def risk_probability(features: np.ndarray) -> np.ndarray:
    """Each person's true chance of being high risk: the weight of their coin.

    The label is drawn from this probability (``sample_cohort``). Demo 5 also reads it to
    show the most any model can get right about a person it never saw (Demo guide §5.1).
    """
    # Take the six clinical columns out of the table by position.
    age, diabetes, asthma, weight, blood_pressure, smoker = (features[:, i] for i in range(6))
    # A logistic model: start from a base score and add a fixed amount for each risk factor. The numbers are
    # invented for the demo. (weight >= 2) is 1 for overweight or obese, (blood_pressure >= 2) for high or worse.
    logit = (
        -1.35
        + 0.034 * (age - 55)
        + 0.9 * smoker
        + 0.55 * diabetes
        + 0.22 * asthma
        + 0.32 * (weight >= 2)
        + 0.30 * (blood_pressure >= 2)
    )
    # The logistic (sigmoid) function turns the score into a probability between 0 and 1.
    return 1.0 / (1.0 + np.exp(-logit))


def hold_out_for_tre(
    n_rows: int, rng: np.random.Generator, holdout_fraction: float = 0.5
) -> tuple[np.ndarray, np.ndarray]:
    """TECH 6: reserve rows the research team never receives."""
    # Returns (researcher indices, holdout indices); the holdout never reaches fit().
    # Shuffle the row numbers 0..n_rows-1 into a random order.
    order = rng.permutation(n_rows)
    # How many rows the TRE keeps (500 of 1,000 with the default 0.5).
    n_holdout = int(round(n_rows * holdout_fraction))
    # The first n_holdout shuffled numbers go to the TRE; the rest to the researcher.
    return order[n_holdout:], order[:n_holdout]


def data_dictionary(n_noise: int, n_researcher: int, n_holdout: int, seed: int) -> dict:
    """TECH 8 / Appendix C: what the model consumes, in a fixed format."""
    # Describe each column: its name, its position in the table and how its values are coded.
    names = feature_names(n_noise)
    features = []
    for index, name in enumerate(names):
        if name == "weight":
            encoding = "ordinal:" + ",".join(WEIGHT_LEVELS)
        elif name == "blood_pressure":
            encoding = "ordinal:" + ",".join(BP_LEVELS)
        elif name in {"diabetes", "asthma", "smoker"}:
            encoding = "binary"
        elif name == "age":
            encoding = "int"
        else:
            encoding = "float64"
        features.append({"name": name, "indices": [index], "encoding": encoding})

    # The dictionary saved as data_dictionary.json: dataset, columns, the split, the output and the model library.
    return {
        "dataset": "synthetic_risk_cohort",
        "preprocessing": "graimatter_demo.cohort.sample_cohort",
        "features": features,
        "splits": {
            "researcher_rows": n_researcher,
            "tre_set_aside_rows": n_holdout,
            "seed": seed,
            "note": "Set-aside rows are never given to the research team.",
        },
        "outputs": {
            "name": TARGET_NAME,
            "type": "classification",
            "encoding": "predict_proba",
            "n_outputs": 2,
        },
        "model": {
            "library": "scikit-learn",
            "random_seed": seed,
        },
    }
