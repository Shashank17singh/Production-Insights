# Production Insights

Production Insights is a Python dashboard for exploring measured industrial energy use, evaluating short-term forecasts, testing quality classifiers, and logging production shifts.

[Live dashboard](https://production-insights.onrender.com/) · [Energy analytics](https://production-insights.onrender.com/analytics) · [Quality models](https://production-insights.onrender.com/quality) · [Shift reports](https://production-insights.onrender.com/?dataset=demo)

| Module | What you can explore |
| --- | --- |
| Plant energy | 35,040 quarter-hour readings from DAEWOO Steel, with date and load filters, peak demand, and CSV export |
| Forecast backtest | Compare predicted and measured energy use across 5,856 held-out readings |
| Quality models | Inspect held-out results and classify steel defects or machine failures from example or custom measurements |
| Shift reporting | Review output, rejects, and target attainment. Private mode adds data entry and an audit trail |

## Run locally

The dashboard runs with Python 3.10 or later and needs no extra packages for local use.

```bash
git clone https://github.com/Shashank17singh/Production-Insights.git
cd Production-Insights
python app.py
```

Open [localhost:8000](http://127.0.0.1:8000). For local shift entry, choose **Shift reports** and then **My records**. Records are stored in `production.sqlite3`.

## Historical plant analytics

The default view profiles **35,040 real, 15-minute electricity readings** from DAEWOO Steel Co. in Gwangyang, South Korea. Filter the year by date or load category to review energy use, peak demand, and the load mix. Export every matching reading, including the stored backtest prediction when available.

The [Kaggle dataset](https://www.kaggle.com/datasets/joebeachcapital/steel-industry-energy-consumption) republishes [Steel Industry Energy Consumption](https://doi.org/10.24432/C52G8C) by Sathishkumar V. E., Changsun Shin, and Yongyun Cho under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The bundled derivative retains timestamps, measured consumption, and load category, with backtest predictions added. Closing-midnight timestamps are normalized to interval starts in plant-local time. The source file hash and run metadata are recorded in `data/energy_metadata.json`.

The histogram gradient boosting model forecasts the next 15-minute interval from calendar and lagged consumption features. It was fitted on January–October 2018 and evaluated on **5,856 later readings** from November–December. Held-out MAE was **4.08 kWh**, versus **5.16 kWh** for predicting the previous reading. RMSE was **8.38 kWh**. Backtest predictions at each time use only readings available before that interval. The site displays a historical evaluation.

To rebuild the data artifact after downloading `Steel_industry_data.csv` from Kaggle:

    python -m pip install -r requirements-training.txt
    python prepare_energy.py path/to/Steel_industry_data.csv

## Reporting and operations

- View output, accepted units, rejects, target attainment, and missing weekday shifts.
- Enter shift totals with range checks and duplicate prevention. Use **Edit** to correct a record and review its audit history.
- Download an Excel-compatible CSV for the selected week.
- Keep public sample records and protected operating records separate. The sample shift figures are fictional.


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

## Deploy the public demo on Render

Use a Python web service connected to the `main` branch. The public demo runs on the Free plan in Singapore and uses a temporary SQLite file for sample shift data.

| Setting | Value |
| --- | --- |
| Build command | `pip install -r requirements.txt && python -m unittest discover -q` |
| Start command | `gunicorn --bind 0.0.0.0:$PORT --workers 2 --threads 2 --preload --access-logfile - wsgi:application` |
| Environment variable | `PUBLIC_DEMO=1` |
| Environment variable | `DATABASE_PATH=/tmp/production-insights.sqlite3` |
| Health check path | `/healthz` |

[Open the Render demo](https://production-insights.onrender.com/). Render's [free services](https://render.com/docs/free) can spin down after inactivity. Use the private deployment below for persistent operational records.

## Private deployment

The Compose configuration runs Gunicorn as a non-root user on a **single host** and stores SQLite data on a persistent Docker volume. Private operations authenticate one configured operator account. Deploy the container behind an HTTPS reverse proxy on the same host, upstream to `127.0.0.1:8000`. Enable request throttling on authenticated routes at your proxy.

Provide these environment variables through your deployment secret store or an untracked local `.env` file:

- `OPERATOR_USER` — the operator username.
- `OPERATOR_PASSWORD` — a generated password of 16 characters or more.
- `APP_ORIGIN` — your exact HTTPS origin, such as `https://operations.example.com`, without a trailing slash.

    docker compose up --build -d

The proxy should forward the request to the loopback port and preserve the original `Origin` header. Use `/healthz` for readiness checks and collect the container logs. Restrict access to the private dashboard using your organization's proxy policy. The free hosted demo serves historical plant analytics, sample shift reports, and stateless quality predictions; deploy the private configuration to store operational records.

### Back up and restore

Create backups with a new filename and store a copy off the application host:

    docker compose exec dashboard python app.py --database /data/production.sqlite3 --backup /data/production-backup-2026-12-14.sqlite3
    docker compose cp dashboard:/data/production-backup-2026-12-14.sqlite3 ./production-backup-2026-12-14.sqlite3

Verify a restored copy separately before replacing operational data. To inspect a backup, copy it to a new location and run `python app.py --database PATH_TO_COPY`, then check **Shift reports → My records** and the expected audit history. If replacing an active database, stop all processes using it, preserve the old volume as a rollback copy, and restore into an empty volume without pre-existing SQLite WAL or SHM files.

## Checks

    python -m unittest discover -v

The tests cover authorization, cross-origin write rejection, duplicate and stale-write handling, audit history, legacy database migration, verified backup, model input validation, and historical filters and exports.
