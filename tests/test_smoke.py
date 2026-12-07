import io, os, re, tempfile, unittest

_tmp = tempfile.mkdtemp()
os.environ["TRACKER_DATA"] = os.path.join(_tmp, "applications.csv")
os.environ["TRACKER_SECRET"] = "test-secret"
import app as appmod, data, fetcher  # noqa: E402


class Smoke(unittest.TestCase):
    def setUp(self):
        if os.path.exists(data.DATA_PATH):
            os.remove(data.DATA_PATH)
        appmod.PASSWORD = ""
        self.c = appmod.app.test_client()
        self.tok = re.search(r'name="csrf" value="([^"]+)"', self.c.get("/add").text).group(1)

    def post(self, url, **kw):
        return self.c.post(url, data={"csrf": self.tok, **kw}, follow_redirects=True)

    def test_empty_dashboard(self):
        self.assertIn("No applications yet", self.c.get("/").text)

    def test_add_edit_stage_delete_and_charts(self):
        self.assertIn("Application added", self.post("/add", title="Designer", org="Acme", type="Job", stage="applied", deadline="2099-01-01", action="save").text)
        df = data.load()
        self.assertEqual(len(df), 1)
        self.assertNotEqual(df.iloc[0]["applied"], "")
        self.assertIn("data:image/png;base64", self.c.get("/").text)
        i = df.iloc[0]["id"]
        self.post(f"/stage/{i}", stage="offer")
        self.assertEqual(data.get(i)["stage"], "offer")
        self.post(f"/edit/{i}", title="Lead Designer", org="Acme", type="Job", stage="offer", action="save")
        self.assertEqual(data.get(i)["title"], "Lead Designer")
        self.assertEqual(self.c.get("/applications").status_code, 200)
        self.post(f"/delete/{i}")
        self.assertEqual(len(data.load()), 0)

    def test_validation_and_html_escaping(self):
        self.assertIn("required", self.post("/add", title="", org="", action="save").text)
        self.post("/add", title="<script>alert(1)</script>", org="X", action="save")
        self.assertNotIn("<script>alert(1)</script>", self.c.get("/applications").text)

    def test_csrf_required(self):
        self.assertEqual(self.c.post("/add", data={"title": "a", "org": "b"}).status_code, 400)

    def test_import_dedupe_and_formula_safe_export(self):
        csv = b"Role,Company,Link\n=cmd|x,Evil,https://a.example/1\nDev,Acme,https://a.example/2\nDev,Acme,\n"
        self.c.post("/import", data={"csrf": self.tok, "file": (io.BytesIO(csv), "x.csv")}, content_type="multipart/form-data")
        self.assertEqual(len(data.load()), 2)
        self.assertIn("'=cmd|x", data.export_csv())

    def test_search_and_sort(self):
        for t, o in [("Zed", "A"), ("Alpha", "B")]:
            data.add({"title": t, "org": o})
        self.assertEqual(len(data.query(data.load(), q="alp")), 1)
        self.assertEqual(data.query(data.load(), sort="title").iloc[0]["title"], "Alpha")

    def test_login_gate(self):
        appmod.PASSWORD = "pw"
        self.assertEqual(appmod.app.test_client().get("/").status_code, 302)

    def test_autofill_blocks_private_addresses(self):
        for u in ("http://127.0.0.1/", "http://localhost:5000/", "http://169.254.169.254/", "ftp://example.com"):
            with self.assertRaises(ValueError):
                fetcher.autofill(u)


if __name__ == "__main__":
    unittest.main()
