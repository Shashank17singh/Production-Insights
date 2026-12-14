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
