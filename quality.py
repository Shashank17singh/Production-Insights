"""Serve the trained decision tree using the Python standard library."""

from html import escape
from struct import pack, unpack


def predict(artifact, measurements):
    node = artifact["nodes"][0]
    while not isinstance(node, str):
        feature, threshold, left, right = node
        value = unpack("f", pack("f", float(measurements[feature])))[0]
        node = artifact["nodes"][left if value <= threshold else right]
    return node


def render_quality(template, artifact, sample):
    examples = artifact["examples"]
    index = int(sample) if sample in {str(i) for i in range(len(examples))} else 0
    example = examples[index]
    predicted = predict(artifact, example["features"])
    measurements = zip(artifact["features"], example["features"], strict=True)
    evaluation = artifact["evaluation"]
    return template.substitute(
        options="".join(
            f'<option value="{i}"{" selected" if i == index else ""}>Inspection {i + 1}</option>'
            for i in range(len(examples))
        ),
        predicted=escape(predicted),
        actual=escape(example["actual"]),
        comparison="Match" if predicted == example["actual"] else "Different labels",
        accuracy=f'{evaluation["accuracy"]:.1%}',
        macro_f1=f'{evaluation["macro_f1"]:.3f}',
        baseline=f'{evaluation["baseline_accuracy"]:.1%}',
        test_count=evaluation["test"],
        features="".join(
            f"<tr><td>{escape(name.replace('_', ' '))}</td><td>{value:,g}</td></tr>"
            for name, value in measurements
        ),
    )
