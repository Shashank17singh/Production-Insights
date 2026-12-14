"""Gunicorn entry point. Operations mode requires credentials and an HTTPS origin."""

import os
from pathlib import Path

from app import make_app

database = Path(os.environ.get("DATABASE_PATH", "/data/production.sqlite3"))
if os.environ.get("PUBLIC_DEMO") == "1":
    application = make_app(database, public_demo=True)
else:
    required = ("OPERATOR_USER", "OPERATOR_PASSWORD", "APP_ORIGIN")
    if not all(os.environ.get(name) for name in required):
        raise RuntimeError("Configure OPERATOR_USER, OPERATOR_PASSWORD, and APP_ORIGIN.")
    application = make_app(
        database,
        operator=os.environ["OPERATOR_USER"],
        password=os.environ["OPERATOR_PASSWORD"],
        origin=os.environ["APP_ORIGIN"],
    )
