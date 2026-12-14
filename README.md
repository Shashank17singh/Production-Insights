# Production Data and Reporting Dashboard

A local app for tracking production and rejects by date and shift. It uses Python, SQLite, HTML, and CSS. The built-in demonstration uses fictional plywood plant data.

## Run it

1. Extract the ZIP and open a terminal in the extracted project folder.
2. Run **`python app.py`** with Python 3.10 or later. On Windows, **`py app.py`** also works.
3. Open **http://127.0.0.1:8000** in your browser.

The app creates `production.sqlite3` in the project folder on first launch. Keep this file to retain your records. Run `python app.py --port 8080` if port 8000 is busy. Press Ctrl+C to stop the server.

## Demo walkthrough

1. In **Sample data**, pick a date using **Week starting**. The dashboard normalizes it to that week's Monday. The initially selected sample week includes nine shift entries and one deliberately missing Friday night shift.
2. Review output, accepted units, reject rate, target attainment, and the shift log. Download the selected week's CSV and open it in Excel.
3. In **My records**, log a shift using today's date, a target of 850, output of 820, and 16 rejects. The report will show 804 accepted units.
4. Submit the same date and shift again. The app shows a duplicate warning and preserves the existing entry. Try entering more rejects than produced to see the validation message.

Sample data and your own records have separate views and exports. The missing-entry check expects two shifts per weekday and only checks dates before today. Weekend records can still be logged and included in reports. The app runs on your computer through localhost.

## Design

- SQLite stores each shift. A composite primary key on dataset, date, and shift enforces uniqueness.
- Python validates required fields and numeric ranges before saving. SQLite also enforces the key count constraints.
- SQL selects rows for the report period. Python aggregates weekly totals, checks for gaps, and writes the CSV.
- Accepted units = produced − rejects. Reject rate = rejects ÷ produced. Target attainment = produced ÷ target. Rates are shown as a dash if the denominator is zero.

## Host a public demo

Use Python 3.10 or newer and run `python app.py --public-demo`. This mode uses the host's `PORT`, listens on all interfaces, and serves fictional sample reports and their CSV exports. Use local mode to enter and keep your own shift data.

## Quality model

Open **Quality model** to classify example steel faults using a trained decision tree. The classifier's input is a set of inspection measurements, which is separate from the shift log. The dataset contains examples of existing defects and cannot support a defect-free versus defective prediction.

Training used the [Faulty Steel Plates CSV on Kaggle](https://www.kaggle.com/datasets/uciml/faulty-steel-plates), originally published by M. Buscema, S. Terzi, and W. H. Tastle as [Steel Plates Faults](https://doi.org/10.24432/C5J88N) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The JSON includes the fitted tree, training provenance, and seven inspection samples from the held-out set.

A stratified 80/20 split held out 389 of 1,941 records. Five-fold cross-validation on the training set selected the tree size using macro F1. Held-out accuracy was **74.0%** and macro F1 was **0.721**. The most-frequent-class baseline scored **34.7% accuracy** and **0.074 macro F1**.

To reproduce the training, download the Kaggle CSV, install the training packages, and rerun the training script.

    python -m pip install -r requirements-training.txt
    python train_quality_model.py path/to/faults.csv

The dashboard loads the fitted tree from JSON and needs only the Python standard library.
