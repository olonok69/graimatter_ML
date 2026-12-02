"""Open demo 1's nearest-neighbour model and read the training rows out of it.

Run demo 1 first (it writes demo/output/raw_knn.joblib), then, from the repository root:

    python demo/show_knn_rows.py

No attack is involved. A k-nearest-neighbours model has no learned parameters: fit() copies
the training table into the object (model._fit_X) and the labels next to it (model._y), and
predict() looks up the closest stored rows. Saving the model saves the table. The script shows
it three ways: the raw bytes of the file (what a hex editor shows), the object after loading,
and a row-by-row comparison with the researcher's training set.

Walkthrough: Demo guide §1.6 (docs/guide/Demo_Guide_EN.md); technical guide §16 and §19.6.

Only load model files you made yourself: joblib.load(), like pickle, runs whatever the file
tells it to (demo 4, Demo guide §4.3).
"""

from __future__ import annotations

import sys
from pathlib import Path

import joblib
import numpy as np

DEMO_DIR = Path(__file__).resolve().parent
if str(DEMO_DIR) not in sys.path:
    sys.path.insert(0, str(DEMO_DIR))

from run_demo import N_NOISE, N_ROWS, OUTPUT, SEED  # noqa: E402

from graimatter_demo.cohort import feature_names, hold_out_for_tre, sample_cohort  # noqa: E402

MODEL = OUTPUT / "raw_knn.joblib"
SHOW = 3  # rows printed in full


def researcher_rows() -> tuple[np.ndarray, np.ndarray]:
    """The researcher's 500 training rows, rebuilt exactly as run_demo.py draws them (seed 7)."""
    rng = np.random.default_rng(SEED)
    features, target = sample_cohort(N_ROWS, rng, n_noise=N_NOISE)
    researcher_ids, _ = hold_out_for_tre(N_ROWS, rng, holdout_fraction=0.5)
    return features[researcher_ids], target[researcher_ids]


def main() -> None:
    if not MODEL.exists():
        sys.exit(f"{MODEL} not found. Run demo 1 first: python demo/run_demo.py")
    train_x, train_y = researcher_rows()
    raw = MODEL.read_bytes()

    print("1. The file, as a hex editor sees it")
    block = np.ascontiguousarray(train_x, dtype=np.float64).tobytes()
    offset = raw.find(block)
    print(f"File: {MODEL.name}, {len(raw):,} bytes.")
    if offset >= 0:
        print(
            f"The whole training table sits in it as one block of {len(block):,} bytes, from byte {offset:,}: "
            f"{train_x.shape[0]} rows x {train_x.shape[1]} columns x 8 bytes (float64)."
        )
        first = raw[offset : offset + 16]
        print(f"First 16 bytes there: {first.hex(' ')}")
        print(f"  read as two float64: {np.frombuffer(first, dtype=np.float64).tolist()} (age and diabetes of row 0)")
        print(
            f"Working. {len(block):,} of {len(raw):,} bytes = {len(block) / len(raw):.1%} of the file is the table, "
            "byte for byte. A hex editor shows it; it only takes knowing it is float64 to read it."
        )
    else:
        print("The table is not stored as one raw block in this file (another joblib or numpy version?).")

    print()
    print("2. The same file, loaded in Python")
    model = joblib.load(MODEL)
    stored_x, stored_y = np.asarray(model._fit_X), model.classes_[model._y]
    print(f"type: {type(model).__name__}(n_neighbors={model.n_neighbors})")
    print(f"model._fit_X: {stored_x.shape[0]} rows x {stored_x.shape[1]} columns ({stored_x.dtype})")
    print(f"model._y:     {len(stored_y)} labels (classes {model.classes_.tolist()})")
    names = feature_names(N_NOISE)
    for i in range(SHOW):
        fields = ", ".join(f"{n}={v:g}" for n, v in zip(names[:6], stored_x[i, :6]))
        print(f"  row {i}: {fields}, high_risk={int(stored_y[i])}")

    print()
    print("3. Compared with the researcher's training set (seed 7, rebuilt here)")
    same_rows = int(np.all(stored_x == train_x, axis=1).sum())
    same_labels = int((stored_y == train_y).sum())
    print(f"Rows identical: {same_rows} of {len(train_x)}. Labels identical: {same_labels} of {len(train_y)}.")
    print(
        f"Working. np.all(model._fit_X == training_x, axis=1) is true on {same_rows} rows, every column, "
        f"bit for bit; model.classes_[model._y] == training_y on {same_labels}. No query, no attack: "
        "the model is the data."
    )


if __name__ == "__main__":
    main()
