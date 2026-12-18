"""Production Insights. Run with Python 3.10+."""

import argparse
import base64
import binascii
import csv
import hmac
import io
import json
import os
import sqlite3
from datetime import date, timedelta
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import parse_qs, urlencode, urlsplit
from wsgiref.simple_server import make_server

from energy import EnergyReports
from quality import MODEL_DETAILS, render_quality
from storage import (
    COLUMNS,
    SHIFTS,
    Conflict,
    backup,
    connect,
    initialize,
    load_shift,
    monday,
    read_week,
    save_shift,
)

ROOT = Path(__file__).resolve().parent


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
    demo = dataset == "demo"
    table = "".join(
        f"<tr><td>{format_day(date.fromisoformat(day))}</td><td>{shift}</td>"
        f"<td>{plan:,}</td><td>{total:,}</td><td>{bad:,}</td><td>{total - bad:,}</td>"
        + ("" if demo else f'<td><a href="{edit_url(day, shift)}">Edit</a></td>')
        + "</tr>"
        for day, shift, plan, total, bad in rows
    )
    status_text = f'<p class="notice {"error" if error else "success"}" role="status">{escape(notice)}</p>' if notice else ""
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
        actions_header="" if demo else "<th scope='col'>Actions</th>",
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


def edit_url(day, shift):
    return escape("/shifts/edit?" + urlencode({"date": day, "shift": shift}), quote=True)


def render_edit(template, day, shift, record, audit, error):
    target, produced, rejects, revision = record
    history = "".join(
        f"<tr><td>{version}</td><td>{escape(actor)}</td><td>{escape(timestamp)}</td>"
        + "".join(f"<td>{count:,}</td>" for count in json.loads(current)) + "</tr>"
        for version, actor, timestamp, _, current in audit
    )
    return template.substitute(
        date=day, shift=shift, target=target, produced=produced, rejects=rejects, revision=revision,
        action=edit_url(day, shift), back=escape(week_url("live", monday(date.fromisoformat(day))), quote=True),
        notice=f'<p class="notice error" role="alert">{escape(error)}</p>' if error else "",
        history=history or '<tr><td colspan="6">This record predates audit logging.</td></tr>',
    )


def read_form(environ, limit):
    size = int(environ.get("CONTENT_LENGTH") or 0)
    if not 0 < size <= limit:
        raise ValueError("Invalid form size.")
    query = environ["wsgi.input"].read(size).decode("utf-8", errors="replace")
    return {key: values[0] for key, values in parse_qs(query, max_num_fields=80).items()}


def authenticated(environ, credentials):
    try:
        scheme, value = environ.get("HTTP_AUTHORIZATION", "").split(" ", 1)
        if scheme.lower() != "basic":
            return False
        return hmac.compare_digest(base64.b64decode(value, validate=True), credentials)
    except (ValueError, binascii.Error):
        return False


def make_app(database, *, public_demo=False, operator=None, password=None, origin=None):
    if any((operator, password, origin)):
        parsed = urlsplit(origin or "")
        if (not operator or ":" in operator or not password or len(password) < 16
                or parsed.scheme != "https" or not parsed.netloc or parsed.path
                or parsed.query or parsed.fragment or parsed.username):
            raise ValueError("Configure an operator, a password of 16+ characters, and an HTTPS origin.")
        credentials = f"{operator}:{password}".encode()
    else:
        credentials = None
    demo_week = initialize(database, date.today())
    template = Template((ROOT / "dashboard.html").read_text(encoding="utf-8"))
    stylesheet = (ROOT / "style.css").read_bytes()
    quality_template = Template((ROOT / "quality.html").read_text(encoding="utf-8"))
    energy = EnergyReports(ROOT)
    edit_template = Template((ROOT / "edit.html").read_text(encoding="utf-8"))
    models = {
        "steel": json.loads((ROOT / "quality_model.json").read_text(encoding="utf-8")),
        "maintenance": json.loads((ROOT / "maintenance_model.json").read_text(encoding="utf-8")),
    }

    def app(environ, start_response):
        def response(status, body="", kind="text/plain", headers=()):
            data = body.encode("utf-8") if isinstance(body, str) else body
            start_response(status, [
                ("Content-Type", f"{kind}; charset=utf-8"),
                ("Content-Length", str(len(data))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("X-Frame-Options", "DENY"),
                ("Referrer-Policy", "same-origin"),
                ("Content-Security-Policy", (
                    "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                    "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
                )),
                *headers,
            ])
            return [data]

        today = date.today()
        path = environ["PATH_INFO"]
        method = environ["REQUEST_METHOD"]
        try:
            query = {key: values[0] for key, values in parse_qs(
                environ["QUERY_STRING"], max_num_fields=20
            ).items()}
        except ValueError:
            return response("400 Bad Request", "Invalid query.")
        private = path in ("/shifts", "/shifts/edit") or query.get("dataset") == "live"
        dataset = "live" if private else "demo"
        if public_demo and private:
            return response("404 Not Found", "The public dashboard serves sample data only.")
        if private and credentials and not authenticated(environ, credentials):
            return response("401 Unauthorized", "Operator sign-in required.", headers=[
                ("WWW-Authenticate", 'Basic realm="Production Insights", charset="UTF-8"'),
            ])
        if private and method == "POST":
            expected_origin = origin or f"http://{environ.get('HTTP_HOST', '')}"
            supplied_origin = environ.get("HTTP_ORIGIN")
            if supplied_origin != expected_origin and (origin or supplied_origin):
                return response("403 Forbidden", "Submit this form from the dashboard origin.")
            if not origin and environ.get("HTTP_SEC_FETCH_SITE") == "cross-site":
                return response("403 Forbidden", "Submit this form from the dashboard origin.")
        default_week = monday(today) if private else demo_week
        try:
            week = monday(date.fromisoformat(query.get("week", "")))
            if not 1901 <= week.year <= 9998:
                week = default_week
        except (ValueError, OverflowError):
            week = default_week

        if path == "/healthz" and method == "GET":
            try:
                with connect(database) as connection:
                    connection.execute("SELECT revision FROM shifts LIMIT 1").fetchone()
            except sqlite3.Error:
                return response("503 Service Unavailable", "Database unavailable.")
            return response("200 OK", '{"status":"ok"}', "application/json")
        if method == "GET" and (path in ("/analytics", "/energy.csv") or (path == "/" and not query)):
            try:
                filters = energy.filters(query)
            except ValueError as exc:
                if path == "/energy.csv":
                    return response("422 Unprocessable Entity", str(exc))
                return response("422 Unprocessable Entity", energy.render(energy.filters({}), error=str(exc)), "text/html")
            if path == "/energy.csv":
                return response("200 OK", energy.export(filters), "text/csv", [
                    ("Content-Disposition", 'attachment; filename="steel-plant-energy.csv"'),
                ])
            return response("200 OK", energy.render(filters), "text/html")
        if path == "/style.css" and method == "GET":
            return response("200 OK", stylesheet, "text/css")
        if path == "/quality" and method in ("GET", "POST"):
            model = query.get("model", "steel")
            if model not in MODEL_DETAILS:
                return response("404 Not Found", "Unknown model.")
            try:
                fields = read_form(environ, 8192) if method == "POST" else None
            except ValueError:
                return response("400 Bad Request", "Invalid measurement form.")
            html, error = render_quality(quality_template, models[model], model, query.get("sample", "0"), fields)
            return response("422 Unprocessable Entity" if error else "200 OK", html, "text/html")
        if path == "/report.csv" and method == "GET":
            report = io.StringIO()
            writer = csv.writer(report)
            writer.writerow((*COLUMNS, "accepted"))
            for row in read_week(database, dataset, week):
                writer.writerow((*row, row[3] - row[4]))
            return response("200 OK", report.getvalue(), "text/csv", [
                ("Content-Disposition", f'attachment; filename="production-{dataset}-{week.isoformat()}.csv"'),
            ])
        if path == "/shifts/edit" and method in ("GET", "POST"):
            try:
                day = date.fromisoformat(query.get("date", "")).isoformat()
            except ValueError:
                return response("404 Not Found", "Shift record not found.")
            shift = query.get("shift", "")
            record, audit = load_shift(database, day, shift)
            if record is None:
                return response("404 Not Found", "Shift record not found.")
            status, error = "200 OK", ""
            if method == "POST":
                try:
                    fields = read_form(environ, 4096)
                    revision = int(fields.get("revision", "0"))
                    save_shift(database, {**fields, "date": day, "shift": shift},
                               today, operator or "Local operator", revision)
                except Conflict as exc:
                    status, error = "409 Conflict", str(exc)
                    record, audit = load_shift(database, day, shift)
                except ValueError as exc:
                    status, error = "422 Unprocessable Entity", str(exc)
                else:
                    return response("303 See Other", headers=[
                        ("Location", week_url("live", monday(date.fromisoformat(day)), updated=1)),
                    ])
            return response(status, render_edit(edit_template, day, shift, record, audit, error), "text/html")
        fields, notice = {}, ""
        status = "200 OK"
        if path == "/shifts" and method == "POST":
            try:
                fields = read_form(environ, 4096)
                day = save_shift(database, fields, today, operator or "Local operator")
            except Conflict as exc:
                status, notice = "409 Conflict", str(exc)
            except ValueError as exc:
                status, notice = "422 Unprocessable Entity", str(exc)
            else:
                return response("303 See Other", headers=[("Location", week_url("live", monday(day), saved=1))])
        elif path != "/" or method != "GET":
            return response("404 Not Found", "Page not found.")
        elif private and query.get("saved") == "1":
            notice = "Shift record saved."
        elif private and query.get("updated") == "1":
            notice = "Shift correction saved."
        rows = read_week(database, dataset, week)
        html = render_page(rows, dataset, week, today, demo_week, template, fields, notice,
                           status != "200 OK", public_demo)
        return response(status, html, "text/html")

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    parser.add_argument("--public-demo", action="store_true", help="Serve sample data without record entry.")
    parser.add_argument("--database", type=Path, default=ROOT / "production.sqlite3")
    parser.add_argument("--backup", type=Path, metavar="DESTINATION", help="Create a verified backup and exit.")
    args = parser.parse_args()
    if args.backup:
        backup(args.database, args.backup)
        return
    host = "0.0.0.0" if args.public_demo else "127.0.0.1"
    port = args.port if args.port is not None else int(os.environ.get("PORT", "8000"))
    with make_server(host, port, make_app(args.database, public_demo=args.public_demo)) as server:
        print(f"Serving the dashboard on port {port}.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
