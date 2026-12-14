"""Train the steel defect classifier from Kaggle's Faulty Steel Plates CSV."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn import __version__ as sklearn_version
from sklearn.dummy import DummyClassifier
from sklearn.metrics import accuracy_score, f1_score, classification_report
from sklearn.model_selection import GridSearchCV, StratifiedKFold, train_test_split
from sklearn.tree import DecisionTreeClassifier

from quality import predict

LABELS = {
    "Pastry": "Pastry",
    "Z_Scratch": "Z scratch",
    "K_Scatch": "K scratch",
    "Stains": "Stains",
    "Dirtiness": "Dirtiness",
    "Bumps": "Bumps",
    "Other_Faults": "Other faults",
}


def train(path):
    data = pd.read_csv(path)
    labels = data[list(LABELS)]
    if not labels.isin([0, 1]).all().all() or not labels.sum(axis=1).eq(1).all():
        raise ValueError("Every record must have exactly one fault class.")

    features = list(data.columns.drop(list(LABELS)))
    y = labels.idxmax(axis=1).map(LABELS).to_numpy()
    return fit(data, features, y, path)


def train_maintenance(path):
    data = pd.read_csv(path)
    features = [
        "Air temperature [K]", "Process temperature [K]", "Rotational speed [rpm]",
        "Torque [Nm]", "Tool wear [min]",
    ]
    y = data["Target"].map({0: "No failure", 1: "Failure"})
    if y.isna().any() or set(y) != {"Failure", "No failure"}:
        raise ValueError("Expected both binary machine-failure labels.")
    return fit(data, features, y.to_numpy(), path, balanced=True)


def fit(data, features, y, path, *, balanced=False):
    x = data[features].to_numpy(dtype=np.float32)
    if len(features) not in (5, 27) or not np.isfinite(x).all():
        raise ValueError("Unexpected number of features or non-finite measurements.")
    train_ids, test_ids = train_test_split(
        np.arange(len(data)), test_size=0.2, random_state=42, stratify=y
    )
    x_train, y_train = x[train_ids], y[train_ids]
    x_test, y_test = x[test_ids], y[test_ids]
    search = GridSearchCV(
        DecisionTreeClassifier(random_state=42, class_weight="balanced" if balanced else None),
        {"max_depth": [4, 6, 8, 10, None], "min_samples_leaf": [2, 5, 10]},
        scoring="f1_macro",
        cv=StratifiedKFold(n_splits=5, shuffle=True, random_state=42),
    ).fit(x_train, y_train)
    model = search.best_estimator_
    predicted = model.predict(x_test)
    baseline = DummyClassifier(strategy="most_frequent").fit(x_train, y_train).predict(x_test)
    tree = model.tree_
    report = classification_report(y_test, predicted, output_dict=True, zero_division=0)
    artifact = {
        "features": features,
        "ranges": [[float(x_train[:, i].min()), float(x_train[:, i].max())] for i in range(len(features))],
        "nodes": [
            str(model.classes_[tree.value[i, 0].argmax()])
            if tree.children_left[i] == tree.children_right[i]
            else [int(tree.feature[i]), float(tree.threshold[i]),
                  int(tree.children_left[i]), int(tree.children_right[i])]
            for i in range(tree.node_count)
        ],
        "examples": [
            {"features": data[features].iloc[index].astype(float).tolist(), "actual": str(label)}
            for label in model.classes_
            for index in [next(i for i in test_ids if y[i] == label)]
        ],
        "evaluation": {
            "records": len(data),
            "train": len(train_ids),
            "test": len(test_ids),
            "accuracy": accuracy_score(y_test, predicted),
            "macro_f1": f1_score(y_test, predicted, average="macro"),
            "baseline_accuracy": accuracy_score(y_test, baseline),
            "baseline_macro_f1": f1_score(y_test, baseline, average="macro"),
            "parameters": search.best_params_,
            "per_class": {
                str(label): report[str(label)]
                for label in model.classes_
            },
            "sklearn": sklearn_version,
            "csv_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        },
    }
    assert [predict(artifact, row) for row in x_test] == predicted.tolist()
    return artifact


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--maintenance", action="store_true", help="Train from Kaggle's AI4I CSV.")
    args = parser.parse_args()
    artifact = train_maintenance(args.csv) if args.maintenance else train(args.csv)
    default_model = "maintenance_model.json" if args.maintenance else "quality_model.json"
    output = args.output or Path(__file__).with_name(default_model)
    output.write_text(json.dumps(artifact, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps(artifact["evaluation"], indent=2))
