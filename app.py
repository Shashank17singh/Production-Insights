"""Local production reporting dashboard. Run with Python 3.10+."""

import argparse
import csv
import io
import json
import os
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import parse_qs, urlencode
from wsgiref.simple_server import make_server

from quality import render_quality

ROOT = Path(__file__).resolve().parent
SHIFTS = ("Day", "Night")
COLUMNS = ("date", "shift", "target", "produced", "rejects")
EXAMPLE = (
    (0, "Day", 850, 834, 18), (0, "Night", 800, 802, 20),
    (1, "Day", 850, 869, 13), (1, "Night", 800, 791, 21),
    (2, "Day", 850, 889, 16), (2, "Night", 800, 813, 14),
    (3, "Day", 850, 829, 19), (3, "Night", 800, 780, 24),
    (4, "Day", 850, 863, 15),
)
INSERT = """INSERT INTO shifts (dataset, date, shift, target, produced, rejects)
            VALUES (?, ?, ?, ?, ?, ?)"""


def monday(day):
    return day - timedelta(days=day.weekday())


def initialize(database, today):
    demo_week = monday(today) - timedelta(days=7)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS shifts (
                dataset TEXT NOT NULL CHECK (dataset IN ('demo', 'live')),
                date TEXT NOT NULL,
                shift TEXT NOT NULL CHECK (shift IN ('Day', 'Night')),
                target INTEGER NOT NULL CHECK (target > 0),
                produced INTEGER NOT NULL CHECK (produced >= 0),
                rejects INTEGER NOT NULL CHECK (rejects BETWEEN 0 AND produced),
                PRIMARY KEY (dataset, date, shift)
            )
        """)
        connection.executemany(
            INSERT + " ON CONFLICT (dataset, date, shift) DO NOTHING",
            [("demo", (demo_week + timedelta(days=offset)).isoformat(),
              shift, target, produced, rejects)
             for offset, shift, target, produced, rejects in EXAMPLE],
        )
    return demo_week


def read_week(database, dataset, week):
    with closing(sqlite3.connect(database)) as connection:
        return connection.execute("""
            SELECT date, shift, target, produced, rejects
            FROM shifts
            WHERE dataset = ? AND date >= ? AND date < ?
            ORDER BY date, shift
        """, (dataset, week.isoformat(), (week + timedelta(days=7)).isoformat())).fetchall()


def save_shift(database, fields, today):
    try:
        raw_day, shift, raw_target, raw_output, raw_rejects = (
            fields.get(key, "") for key in COLUMNS
        )
        day = date.fromisoformat(raw_day)
        target, produced, rejects = map(int, (raw_target, raw_output, raw_rejects))
    except ValueError as error:
        raise ValueError("Enter a date and whole numbers for target, produced and rejects.") from error
    if day > today or shift not in SHIFTS:
        raise ValueError("Choose a recognized shift and a date up to today.")
    if not (1 <= target <= 1_000_000 and 0 <= rejects <= produced <= 1_000_000):
        raise ValueError("Target must be positive. Rejects must be between zero and produced. Counts are capped at 1,000,000.")
    try:
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute(INSERT, ("live", day.isoformat(), shift, target, produced, rejects))
    except sqlite3.IntegrityError as error:
        raise ValueError("That date and shift already exist. The original entry was kept.") from error
    return day


def format_day(day):
    return day.strftime("%a, %d %b").replace(", 0", ", ")


def percent(numerator, denominator):
    return f"{numerator / denominator:.1%}" if denominator else "—"


def week_url(dataset, week, path="/", **extra):
    return path + "?" + urlencode({"dataset": dataset, "week": week.isoformat(), **extra})


def render_page(rows, dataset, week, today, demo_week, template, fields, notice, error, public_demo):
    days = [week + timedelta(days=offset) for offset in range(7)]
    target = sum(row[2] for row in rows)
    produced = sum(row[3] for row in rows)
    rejects = sum(row[4] for row in rows)
    recorded = {(row[0], row[1]) for row in rows}
    missing = [
        f"{format_day(day)} · {shift}"
        for day in days[:5] if day < today
        for shift in SHIFTS if (day.isoformat(), shift) not in recorded
    ]
    daily = {
        day: sum(row[3] for row in rows if row[0] == day.isoformat())
        for day in days
    }
    scale = max(max(daily.values()), 1)
    chart = "".join(
        f'<li><span>{day:%a}</span><div class="track" aria-hidden="true">'
        f'<i style="width:{count / scale:.2%}"></i></div><strong>{count:,}</strong></li>'
        for day, count in daily.items()
    )
    table = "".join(
        f"<tr><td>{format_day(date.fromisoformat(day))}</td><td>{shift}</td>"
        f"<td>{plan:,}</td><td>{total:,}</td><td>{bad:,}</td><td>{total - bad:,}</td></tr>"
        for day, shift, plan, total, bad in rows
    )
    status_text = f'<p class="notice {"error" if error else "success"}" role="status">{escape(notice)}</p>' if notice else ""
    demo = dataset == "demo"
    return template.substitute(
        demo_url=escape(week_url("demo", demo_week), quote=True),
        live_url=escape(week_url("live", monday(today)), quote=True),
        demo_current='aria-current="page"' if demo else '',
        live_current='' if demo else 'aria-current="page"',
        description="Sample manufacturing data" if demo else "Your locally stored production records",
        dataset=dataset,
        week=week.isoformat(),
        week_end=days[-1].isoformat(),
        csv_url=escape(week_url(dataset, week, "/report.csv"), quote=True),
        previous_url=escape(week_url(dataset, week - timedelta(days=7)), quote=True),
        next_url=escape(week_url(dataset, week + timedelta(days=7)), quote=True),
        produced=f"{produced:,}",
        accepted=f"{produced - rejects:,}",
        rejects=f"{rejects:,}",
        reject_rate=percent(rejects, produced),
        attainment=percent(produced, target),
        target=f"{target:,}",
        chart=chart,
        missing_count=len(missing),
        missing_entries="".join(f"<li>{item}</li>" for item in missing) or "<li>All past scheduled shifts are recorded.</li>",
        table=table or '<tr><td colspan="6" class="empty">No shift entries for this week.</td></tr>',
        live_nav_hidden='hidden' if public_demo else '',
        entry_hidden="hidden" if demo else "",
        status=status_text,
        today=today.isoformat(),
        form_date=escape(fields.get("date", today.isoformat()), quote=True),
        day_selected="selected" if fields.get("shift") == "Day" else "",
        night_selected="selected" if fields.get("shift") == "Night" else "",
        form_target=escape(fields.get("target", ""), quote=True),
        form_produced=escape(fields.get("produced", ""), quote=True),
        form_rejects=escape(fields.get("rejects", ""), quote=True),
    )


def make_app(database, *, public_demo=False):
    demo_week = initialize(database, date.today())
    template = Template((ROOT / "dashboard.html").read_text(encoding="utf-8"))
    stylesheet = (ROOT / "style.css").read_bytes()
    quality_template = Template((ROOT / "quality.html").read_text(encoding="utf-8"))
    quality_artifact = json.loads((ROOT / "quality_model.json").read_text(encoding="utf-8"))

    def app(environ, start_response):
        today = date.today()
        path = environ["PATH_INFO"]
        method = environ["REQUEST_METHOD"]
        query = parse_qs(environ["QUERY_STRING"])
        dataset = "live" if query.get("dataset") == ["live"] else "demo"
        default_week = monday(today) if dataset == "live" else demo_week
        try:
            week = monday(date.fromisoformat(query.get("week", [""])[0]))
            # Leave space for adjacent weeks and date arithmetic.
            if not 1901 <= week.year <= 9998:
                week = default_week
        except (ValueError, OverflowError):
            week = default_week
        if public_demo and (method == "POST" or dataset == "live"):
            start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
            return [b"The public dashboard serves sample data only."]
        fields, notice, error = {}, "", False
        if method == "POST" and path == "/shifts":
            length = int(environ.get("CONTENT_LENGTH") or 0)
            if not 0 < length <= 4096:
                start_response("400 Bad Request", [("Content-Type", "text/plain; charset=utf-8")])
                return [b"Invalid form size."]
            values = parse_qs(environ["wsgi.input"].read(length).decode("utf-8", errors="replace"))
            fields = {key: entries[0] for key, entries in values.items()}
            dataset = "live"
            try:
                day = save_shift(database, fields, today)
            except ValueError as exc:
                notice, error = str(exc), True
            else:
                start_response("303 See Other", [("Location", week_url("live", monday(day), saved=1))])
                return [b""]
        elif method == "GET" and path == "/quality":
            sample = query.get("sample", ["0"])[0]
            html = render_quality(quality_template, quality_artifact, sample)
            start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
            return [html.encode("utf-8")]
        elif method == "GET" and path == "/style.css":
            start_response("200 OK", [("Content-Type", "text/css; charset=utf-8")])
            return [stylesheet]
        elif method == "GET" and path == "/report.csv":
            report = io.StringIO()
            writer = csv.writer(report)
            writer.writerow((*COLUMNS, "accepted"))
            for row in read_week(database, dataset, week):
                writer.writerow((*row, row[3] - row[4]))
            start_response("200 OK", [
                ("Content-Type", "text/csv; charset=utf-8"),
                ("Content-Disposition", f'attachment; filename="production-{dataset}-{week.isoformat()}.csv"'),
            ])
            return [report.getvalue().encode("utf-8")]
        elif method != "GET" or path != "/":
            start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
            return [b"Page not found."]
        elif query.get("saved") == ["1"] and dataset == "live":
            notice = "Shift record saved."
        rows = read_week(database, dataset, week)
        html = render_page(rows, dataset, week, today, demo_week, template, fields, notice, error, public_demo)
        start_response("422 Unprocessable Entity" if error else "200 OK", [
            ("Content-Type", "text/html; charset=utf-8"),
            ("Cache-Control", "no-store"),
        ])
        return [html.encode("utf-8")]

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--public-demo", action="store_true", help="Serve sample data without record entry.")
    parser.add_argument("--database", type=Path, default=ROOT / "production.sqlite3")
    args = parser.parse_args()
    host = "0.0.0.0" if args.public_demo else "127.0.0.1"
    port = args.port if args.port is not None else int(os.environ.get("PORT", 8000))
    with make_server(host, port, make_app(args.database, public_demo=args.public_demo)) as server:
        print(f"Serving the dashboard on port {port}.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
