"""Read-only steel plant energy reports and the chronological forecast backtest."""

import csv
import gzip
import io
import json
from collections import defaultdict
from datetime import date
from html import escape
from string import Template
from typing import NamedTuple
from urllib.parse import urlencode


class Reading(NamedTuple):
    interval: str
    kwh: float
    load: str
    forecast: str


LOADS = ("Light", "Medium", "Maximum")
COLORS = {"Light": "light", "Medium": "medium", "Maximum": "maximum"}


class EnergyReports:
    def __init__(self, root):
        self.template = Template((root / "energy.html").read_text(encoding="utf-8"))
        self.metadata = json.loads((root / "data/energy_metadata.json").read_text(encoding="utf-8"))
        with gzip.open(root / "data/energy.csv.gz", "rt", encoding="utf-8", newline="") as source:
            self.readings = tuple(
                Reading(row["interval_start"], float(row["energy_kwh"]), row["load"], row["backtest_kwh"])
                for row in csv.DictReader(source)
            )
        if len(self.readings) != self.metadata["rows"]:
            raise ValueError("Energy data does not match its published record count.")
        self.first = date.fromisoformat(self.readings[0].interval[:10])
        self.last = date.fromisoformat(self.readings[-1].interval[:10])

    def filters(self, query):
        try:
            start = date.fromisoformat(query.get("start", self.first.isoformat()))
            end = date.fromisoformat(query.get("end", self.last.isoformat()))
            load = query.get("load", "All")
            if not (self.first <= start <= end <= self.last and load in ("All", *LOADS)):
                raise ValueError
        except ValueError:
            raise ValueError(f"Select a valid date range from {self.first} through {self.last}.") from None
        return start, end, load

    def select(self, start, end, load):
        lower, upper = start.isoformat(), end.isoformat() + " 23:59"
        return [reading for reading in self.readings if lower <= reading.interval <= upper
                and (load == "All" or reading.load == load)]

    def export(self, filters):
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("interval_start_local", "actual_kwh", "load_type", "backtest_predicted_kwh"))
        for interval, kwh, load, forecast in self.select(*filters):
            writer.writerow((interval, f"{kwh:.2f}", load, forecast))
        return output.getvalue()

    def render(self, filters, *, error=""):
        start, end, load = filters
        readings = self.select(*filters)
        daily = (end - start).days <= 31
        consumption = defaultdict(float)
        usage_by_load = dict.fromkeys(LOADS, 0.0)
        for row in readings:
            key = row.interval[:10 if daily else 7]
            consumption[key] += row.kwh
            usage_by_load[row.load] += row.kwh
        total = sum(usage_by_load.values())
        peak = max(readings, key=lambda item: item.kwh, default=None)
        scale = max(max(consumption.values(), default=0), 1)
        chart = "".join(
            f'<li><span>{self.period_label(key, daily)}</span>'
            f'<div class="track" aria-hidden="true"><i style="width:{value / scale:.2%}"></i></div>'
            f'<strong>{value:,.0f}</strong></li>'
            for key, value in consumption.items()
        )
        breakdown = "".join(
            f'<li><div class="load-label"><span>{name}</span><strong>{value:,.0f} kWh</strong></div>'
            f'<div class="track" aria-hidden="true"><i class="{COLORS[name]}" '
            f'style="width:{value / total if total else 0:.2%}"></i></div></li>'
            for name, value in usage_by_load.items()
        )
        meta = self.metadata
        forecast_rows = "".join(
            f"<tr><td>{day}</td><td>{actual:,.2f}</td><td>{estimate:,.2f}</td>"
            f"<td>{estimate - actual:+,.2f}</td></tr>"
            for day, actual, estimate in meta["daily"]
        )
        query = escape(urlencode({"start": start, "end": end, "load": load}), quote=True)
        return self.template.substitute(
            start=start.isoformat(), end=end.isoformat(), first=self.first, last=self.last,
            load_options="".join(f'<option{" selected" if option == load else ""}>{option}</option>'
                                 for option in ("All", *LOADS)),
            error=f'<p class="notice error" role="alert">{escape(error)}</p>' if error else "",
            total=f"{total:,.0f}",
            average=f"{total / len(readings):,.2f}" if readings else "—",
            peak=f"{peak.kwh * 4:,.1f}" if peak else "—",
            peak_interval=peak.interval if peak else "No readings",
            intervals=f"{len(readings):,}",
            full_count=f'{meta["rows"]:,}',
            chart=chart or "<li>No readings match this filter.</li>",
            bucket="Daily" if daily else "Monthly",
            breakdown=breakdown,
            csv_url=f"/energy.csv?{query}",
            holdout=f'{meta["holdout_start"]} to {meta["holdout_end"]}',
            holdout_rows=f'{meta["holdout_rows"]:,}',
            mae=f'{meta["mae"]:.2f}',
            rmse=f'{meta["rmse"]:.2f}',
            baseline=f'{meta["persistence_mae"]:.2f}',
            forecast_rows=forecast_rows,
            dataset=escape(meta["source"], quote=True), original=escape(meta["original"], quote=True),
        )

    @staticmethod
    def period_label(key, daily):
        day = date.fromisoformat(key if daily else key + "-01")
        return day.strftime("%d %b" if daily else "%b")
