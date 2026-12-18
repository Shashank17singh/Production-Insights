import base64
import io
import secrets
import tempfile
import unittest
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

from app import make_app
from storage import backup, connect, load_shift


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = Path(self.folder.name) / "records.sqlite3"
        self.origin = "https://operations.example.com"
        self.password = secrets.token_urlsafe(24)
        self.app = make_app(self.db, operator="operator", password=self.password, origin=self.origin)
        self.day = date.today().isoformat()
        self.entry = {"date": self.day, "shift": "Day", "target": "850", "produced": "820", "rejects": "16"}
        self.edit = "/shifts/edit?" + urlencode({"date": self.day, "shift": "Day"})

    def request(self, endpoint, data=None, *, authorize=False, origin=None):
        path, _, query = endpoint.partition("?")
        body = urlencode(data or {}).encode()
        env = {
            "PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": "GET" if data is None else "POST",
            "CONTENT_LENGTH": str(len(body)), "wsgi.input": io.BytesIO(body),
        }
        if authorize:
            env["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(f"operator:{self.password}".encode()).decode()
        if origin:
            env["HTTP_ORIGIN"] = origin
        result = []
        payload = b"".join(self.app(env, lambda status, headers: result.append(status))).decode()
        return int(result[0].split()[0]), payload

    def write(self, path, data):
        return self.request(path, data, authorize=True, origin=self.origin)

    def test_protected_operations_and_origin(self):
        self.assertEqual(self.request("/?dataset=live")[0], 401)
        self.assertEqual(self.request("/report.csv?dataset=live")[0], 401)
        self.assertEqual(self.request("/shifts", self.entry, authorize=True, origin="https://other.example")[0], 403)
        self.assertEqual(self.request("/shifts", self.entry, authorize=True)[0], 403)
        self.assertEqual(self.write("/shifts", self.entry)[0], 303)

    def test_record_and_audit_transaction(self):
        self.assertEqual(self.write("/shifts", self.entry)[0], 303)
        self.assertEqual(self.write("/shifts", self.entry)[0], 409)
        corrected = {"target": "850", "produced": "830", "rejects": "15", "revision": "1"}
        self.assertEqual(self.write(self.edit, corrected)[0], 303)
        self.assertEqual(self.write(self.edit, corrected)[0], 409)
        self.assertEqual(self.write(self.edit, {**corrected, "target": "0", "revision": "2"})[0], 422)
        self.assertEqual(self.write(self.edit, {**corrected, "revision": "2"})[0], 303)
        row, audit = load_shift(self.db, self.day, "Day")
        self.assertEqual(row, (850, 830, 15, 2))
        self.assertEqual([entry[0] for entry in audit], [2, 1])
        self.assertEqual(audit[0][1], "operator")
        self.assertIn(",830,15,815", self.request("/report.csv?dataset=live", authorize=True)[1])

    def test_public_demo_does_not_access_operations(self):
        self.assertEqual(self.write("/shifts", self.entry)[0], 303)
        self.app = make_app(self.db, public_demo=True)
        self.assertIn("Sample manufacturing data", self.request("/?dataset=demo")[1])
        self.assertEqual(self.request("/report.csv?dataset=live", authorize=True)[0], 404)
        self.assertEqual(self.write(self.edit, self.entry)[0], 404)
        self.assertEqual(self.request("/healthz")[0], 200)

    def test_custom_predictions_validate_measurements(self):
        self.assertIn("Steel defect classifier", self.request("/quality")[1])
        fields = dict(zip((f"feature_{i}" for i in range(5)), (298.1, 308.6, 1551, 42.8, 0)))
        status, page = self.request("/quality?model=maintenance", fields)
        self.assertEqual(status, 200)
        self.assertIn("Custom measurements", page)
        self.assertEqual(self.request("/quality?model=maintenance", {**fields, "feature_0": "nan"})[0], 422)
        self.assertEqual(self.request("/quality?model=unknown")[0], 404)

    def test_real_data_filters_and_export(self):
        status, page = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("35,040", page)
        self.assertIn("5,856 readings", page)
        status, data = self.request("/energy.csv?start=2018-11-01&end=2018-11-01")
        self.assertEqual(status, 200)
        rows = data.splitlines()
        self.assertEqual(len(rows), 97)
        self.assertTrue(rows[1].startswith("2018-11-01 00:00,"))
        self.assertTrue(rows[-1].startswith("2018-11-01 23:45,"))
        filtered = self.request("/energy.csv?start=2018-11-01&end=2018-11-01&load=Light")[1]
        self.assertTrue(all(",Light," in row for row in filtered.splitlines()[1:]))
        self.assertEqual(self.request("/energy.csv?start=2019-01-01")[0], 422)
        self.assertEqual(self.request("/analytics?load=bogus")[0], 422)

    def test_online_backup_is_restorable(self):
        self.assertEqual(self.write("/shifts", self.entry)[0], 303)
        copy = Path(self.folder.name) / "backup.sqlite3"
        backup(self.db, copy)
        record, audit = load_shift(copy, self.day, "Day")
        self.assertEqual(record[:3], (850, 820, 16))
        self.assertEqual(len(audit), 1)
        with self.assertRaises(FileExistsError):
            backup(self.db, copy)

    def test_legacy_database_keeps_records(self):
        legacy = Path(self.folder.name) / "legacy.sqlite3"
        with connect(legacy) as conn:
            conn.execute("CREATE TABLE shifts(dataset, date, shift, target, produced, rejects, "
                         "PRIMARY KEY(dataset, date, shift))")
            conn.execute("INSERT INTO shifts VALUES('live', ?, 'Day', 850, 820, 16)", (self.day,))
        make_app(legacy)
        self.assertEqual(load_shift(legacy, self.day, "Day"), ((850, 820, 16, 1), []))


if __name__ == "__main__":
    unittest.main()
