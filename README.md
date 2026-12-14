# Production Data and Reporting Dashboard

A Python and SQLite app for weekly manufacturing reports, shift corrections, and inspection model demos.

[Open the public demo](https://production-reporting-dashboard.onrender.com/)

## Reporting and operations

- View output, accepted units, rejects, target attainment, and missing weekday shifts.
- Enter shift totals with range checks and duplicate prevention. Use **Edit** to correct a record and review its audit history.
- Download an Excel-compatible CSV for the selected week.
- Keep public sample records and protected operating records separate. The sample shift figures are fictional.

Run on your computer with Python 3.10 or later:

    python app.py

Open http://127.0.0.1:8000, then choose **My records**. In local mode the app listens only on loopback and stores records in `production.sqlite3`. Press Ctrl+C to stop it.

## Kaggle models

Choose **Quality model** to try either classifier. You can select a held-out record or enter your own measurements. Measurements outside the training range are flagged. The models use decision trees, and the app displays held-out precision and recall for each class.

| Model | Kaggle dataset | Held-out records | Accuracy | Macro F1 |
| --- | --- | ---: | ---: | ---: |
| Steel defect type | [Faulty Steel Plates](https://www.kaggle.com/datasets/uciml/faulty-steel-plates) | 389 | 74.0% | 0.721 |
| Machine failure | [Machine Predictive Maintenance Classification](https://www.kaggle.com/datasets/shivamb/machine-predictive-maintenance-classification) | 2,000 | 97.4% | 0.800 |

The steel dataset contains existing faults. The model distinguishes fault types only. The original data is [Steel Plates Faults](https://doi.org/10.24432/C5J88N) by M. Buscema, S. Terzi, and W. H. Tastle.

The machine dataset mirrors the synthetic [AI4I 2020 Predictive Maintenance Dataset](https://doi.org/10.24432/C5HS5C) by Stephan Matzka. The model detected 42 of 68 test failures (61.8% recall at 60.9% precision). Always predicting no failure reached 96.6% accuracy and detected zero failures. Treat these results as a benchmark and validate with equipment-specific data before using predictions in operations.

Both original datasets are under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Fitted trees and labeled test examples are included. The source CSVs can be downloaded from Kaggle. To reproduce the runs with Python 3.12:

    python -m pip install -r requirements-training.txt
    python train_quality_model.py path/to/faults.csv
    python train_quality_model.py --maintenance path/to/predictive_maintenance.csv

Training uses a stratified 80/20 split and selects tree settings by five-fold macro F1 cross-validation on the training subset. IDs and target-derived columns are excluded. Model JSON includes CSV checksums, test metrics, and training ranges. Inference uses Python's standard library.

## Private deployment

The Compose configuration runs Gunicorn as a non-root user on a **single host** and stores SQLite data on a persistent Docker volume. Private operations authenticate one configured operator account. Deploy the container behind an HTTPS reverse proxy on the same host, upstream to `127.0.0.1:8000`. Enable request throttling on authenticated routes at your proxy.

Provide these environment variables through your deployment secret store or an untracked local `.env` file:

- `OPERATOR_USER` — the operator username.
- `OPERATOR_PASSWORD` — a generated password of 16 characters or more.
- `APP_ORIGIN` — your exact HTTPS origin, such as `https://operations.example.com`, without a trailing slash.

    docker compose up --build -d

The proxy should forward the request to the loopback port and preserve the original `Origin` header. Use `/healthz` for readiness checks and collect the container logs. Restrict access to the private dashboard using your organization's proxy policy. The free hosted demo serves sample reports and stateless predictions; deploy the private configuration to store operational records.

### Back up and restore

Create backups with a new filename and store a copy off the application host:

    docker compose exec dashboard python app.py --database /data/production.sqlite3 --backup /data/production-backup-2026-12-14.sqlite3
    docker compose cp dashboard:/data/production-backup-2026-12-14.sqlite3 ./production-backup-2026-12-14.sqlite3

Verify a restored copy separately before replacing operational data. To inspect a backup, copy it to a new location and run `python app.py --database PATH_TO_COPY`, then check **My records** and the expected audit history. If replacing an active database, stop all processes using it, preserve the old volume as a rollback copy, and restore into an empty volume without pre-existing SQLite WAL or SHM files.

## Checks

    python -m unittest discover -v

The tests cover authorization, cross-origin write rejection, duplicate and stale-write handling, audit history, legacy database migration, verified backup, and model input validation.
