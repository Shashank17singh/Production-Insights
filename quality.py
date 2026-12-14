"""Serve the trained decision tree using the Python standard library."""

from html import escape
from math import isfinite
from struct import pack, unpack


def predict(artifact, measurements):
    node = artifact["nodes"][0]
    while not isinstance(node, str):
        feature, threshold, left, right = node
        value = unpack("f", pack("f", float(measurements[feature])))[0]
        node = artifact["nodes"][left if value <= threshold else right]
    return node


MODEL_DETAILS = {
    "steel": (
        "Steel defect classifier",
        "Classifies existing steel surface defects from 27 inspection measurements.",
        "The source contains existing faults only. It cannot classify an item as defect-free.",
        "https://www.kaggle.com/datasets/uciml/faulty-steel-plates",
    ),
    "maintenance": (
        "Machine failure classifier",
        "Classifies machine failure from five operating measurements in the synthetic AI4I dataset.",
        "The benchmark uses synthetic records. Validate it on equipment-specific data before operational use.",
        "https://www.kaggle.com/datasets/shivamb/machine-predictive-maintenance-classification",
    ),
}


def render_quality(template, artifact, model, sample, fields=None):
    title, description, limitation, source = MODEL_DETAILS[model]
    examples = artifact["examples"]
    index = int(sample) if sample in {str(i) for i in range(len(examples))} else 0
    example = examples[index]
    names = artifact["features"]
    values = ([fields.get(f"feature_{i}", "") for i in range(len(names))] if fields is not None
              else example["features"])
    problem = ""
    predicted = "—"
    try:
        numbers = list(map(float, values))
        if any(not isfinite(value) or abs(value) > 1e30 for value in numbers):
            raise ValueError
        predicted = predict(artifact, numbers)
    except ValueError:
        problem = "Enter a finite number for each measurement."
    outside = "" if problem else ", ".join(
        name.replace("_", " ") for name, value, (low, high)
        in zip(names, numbers, artifact["ranges"], strict=True) if not low <= value <= high
    )
    evaluation = artifact["evaluation"]
    html = template.substitute(
        model=model, title=title, description=description, limitation=limitation, source=source,
        options="".join(
            f'<option value="{i}"{" selected" if i == index else ""}>Inspection {i + 1}</option>'
            for i in range(len(examples))
        ),
        predicted=escape(predicted),
        actual=escape(example["actual"]) if fields is None else "Custom measurements",
        accuracy=f'{evaluation["accuracy"]:.1%}',
        macro_f1=f'{evaluation["macro_f1"]:.3f}',
        baseline=f'{evaluation["baseline_accuracy"]:.1%}',
        test_count=evaluation["test"],
        warning=(
            f'<p class="notice error" role="status">{escape(problem)}</p>' if problem else
            f'<p class="notice warning" role="status">Outside the training range: {escape(outside)}.</p>'
            if outside else ''
        ),
        measurements="".join(
            f'<label>{escape(name.replace("_", " "))}'
            f'<input type="number" name="feature_{i}" step="any" required '
            f'value="{escape(str(value), quote=True)}"></label>'
            for i, (name, value) in enumerate(zip(names, values, strict=True))
        ),
        breakdown="".join(
            f'<tr><td>{escape(label)}</td><td>{metrics["precision"]:.1%}</td>'
            f'<td>{metrics["recall"]:.1%}</td><td>{metrics["f1-score"]:.3f}</td>'
            f'<td>{int(metrics["support"])}</td></tr>'
            for label, metrics in evaluation["per_class"].items()
        ),
    )
    return html, bool(problem)
