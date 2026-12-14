"""Validate the Kaggle meter data and generate the dashboard's historical backtest."""

import argparse
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn import __version__ as sklearn_version
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, root_mean_squared_error

SOURCE = "https://www.kaggle.com/datasets/joebeachcapital/steel-industry-energy-consumption"
ORIGINAL = "https://doi.org/10.24432/C52G8C"
HOLDOUT_START = "2018-11-01"
INTERVAL = pd.Timedelta(minutes=15)
LOAD_TYPES = {"Light_Load": "Light", "Medium_Load": "Medium", "Maximum_Load": "Maximum"}


def prepare(path, output):
    raw = pd.read_csv(path)
    end = pd.to_datetime(raw["date"], format="%d/%m/%Y %H:%M")
    # The source records a day's closing midnight (NSM 0) using that same day's date.
    end += pd.to_timedelta(raw["NSM"].eq(0).astype(int), unit="D")
    start = end - INTERVAL
    expected = pd.date_range("2018-01-01", "2018-12-31 23:45", freq="15min")
    if not pd.DatetimeIndex(start).equals(expected):
        raise ValueError("Expected exactly one reading per 15-minute interval across 2018.")
    energy = raw["Usage_kWh"].astype(float)
    load = raw["Load_Type"].map(LOAD_TYPES)
    if not np.isfinite(energy).all() or (energy < 0).any() or load.isna().any():
        raise ValueError("Meter readings or load types are invalid.")

    features = pd.DataFrame({
        "quarter": start.dt.hour * 4 + start.dt.minute // 15,
        "weekday": start.dt.dayofweek,
        "lag_15m": energy.shift(1),
        "lag_1h": energy.shift(4),
        "lag_24h": energy.shift(96),
        "lag_7d": energy.shift(672),
    })
    holdout = start.ge(HOLDOUT_START)
    training = ~holdout & features.notna().all(axis=1)
    model = HistGradientBoostingRegressor(
        max_iter=160, max_leaf_nodes=31, learning_rate=0.08, random_state=42
    ).fit(features.loc[training], energy.loc[training])
    estimate = model.predict(features.loc[holdout])
    actual = energy.loc[holdout]
    baseline = features.loc[holdout, "lag_15m"]
    daily = pd.DataFrame({
        "date": start.loc[holdout].dt.date.to_numpy(),
        "actual": actual.to_numpy(),
        "estimate": estimate,
    }).groupby("date", as_index=False).sum()
    forecasts = iter(estimate)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "energy.csv.gz").open("wb") as disk:
        with gzip.GzipFile(filename="", fileobj=disk, mode="wb", mtime=0) as packed:
            with io.TextIOWrapper(packed, encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle, lineterminator="\n")
                writer.writerow(("interval_start", "energy_kwh", "load", "backtest_kwh"))
                for ts, kwh, category, test in zip(start, energy, load, holdout, strict=True):
                    writer.writerow((ts.isoformat(sep=" ", timespec="minutes"), f"{kwh:.2f}", category,
                                     f"{next(forecasts):.4f}" if test else ""))
    metadata = {
        "source": SOURCE,
        "original": ORIGINAL,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "rows": len(raw),
        "train_rows": int(training.sum()),
        "holdout_rows": int(holdout.sum()),
        "holdout_start": HOLDOUT_START,
        "holdout_end": start.iloc[-1].date().isoformat(),
        "mae": float(mean_absolute_error(actual, estimate)),
        "rmse": float(root_mean_squared_error(actual, estimate)),
        "persistence_mae": float(mean_absolute_error(actual, baseline)),
        "daily": [[day.isoformat(), round(actual_total, 2), round(forecast_total, 2)]
                  for day, actual_total, forecast_total in daily.itertuples(index=False, name=None)],
        "sklearn": sklearn_version,
    }
    (output / "energy_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print({key: value for key, value in metadata.items() if key != "daily"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("data"))
    args = parser.parse_args()
    prepare(args.csv, args.output)
