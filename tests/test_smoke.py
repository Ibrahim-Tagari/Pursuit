import io, os, re, tempfile, unittest

_tmp = tempfile.mkdtemp()
os.environ["TRACKER_DATA"] = os.path.join(_tmp, "applications.csv")
os.environ["TRACKER_SECRET"] = "test-secret"
os.environ["TRACKER_SCHEDULER"] = "0"
import app as appmod, data, fetcher, notify  # noqa: E402
from unittest import mock  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        for f in ("applications.csv", "reminders.csv", "push_subscriptions.json"):
            p = os.path.join(_tmp, f)
            if os.path.exists(p):
                os.remove(p)
        appmod.PASSWORD = ""
        self.c = appmod.app.test_client()
        self.tok = re.search(r'name="csrf" value="([^"]+)"', self.c.get("/add").text).group(1)

    def post(self, url, **kw):
        return self.c.post(url, data={"csrf": self.tok, **kw}, follow_redirects=True)


class Smoke(Base):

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


SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": "k", "auth": "a"}}


class Reminders(Base):
    def _app(self):
        return data.add({"title": "Designer", "org": "Acme"})

    def test_add_validate_snooze_done_delete(self):
        i = self._app()
        self.assertIn("Reminder set", self.post("/reminders/add", app_id=i, preset="3d", note="Email recruiter").text)
        r = data.reminders()[0]
        self.assertEqual((r["state"], r["note"]), ("upcoming", "Email recruiter"))
        self.assertIn("already passed", self.post("/reminders/add", app_id=i, when="2020-01-01T09:00").text)
        self.assertIn("valid date", self.post("/reminders/add", app_id=i, when="nonsense").text)
        self.post(f"/reminders/{r['id']}/snooze", preset="1w")
        self.post(f"/reminders/{r['id']}/done")
        self.assertEqual(data.reminders()[0]["state"], "done")
        self.post(f"/reminders/{r['id']}/delete")
        self.assertEqual(data.reminders(), [])

    def test_deleting_application_removes_its_reminders(self):
        i = self._app()
        data.add_reminder(i, preset="tomorrow")
        data.delete(i)
        self.assertEqual(len(data.load_reminders()), 0)

    def test_due_reminders_are_sent_once_and_listed(self):
        i = self._app()
        rid = data.add_reminder(i, preset="tomorrow")
        data._edit_rem(rid, due="2020-01-01T07:00:00Z")  # make it overdue
        self.assertEqual(data.due_count(), 1)
        self.assertIn("1 reminder due", self.c.get("/").text)
        notify.add_subscription(SUB)
        with mock.patch.object(notify, "webpush") as wp:
            self.assertEqual(notify.check_due(), 1)
            self.assertEqual(notify.check_due(), 0)  # already sent: never twice
            self.assertEqual(wp.call_count, 1)
        self.assertEqual(data.due_unsent(), [])

    def test_nothing_sent_without_a_subscribed_device(self):
        rid = data.add_reminder(self._app(), preset="tomorrow")
        data._edit_rem(rid, due="2020-01-01T07:00:00Z")
        with mock.patch.object(notify, "webpush") as wp:
            self.assertEqual(notify.check_due(), 0)
            wp.assert_not_called()
        self.assertEqual(len(data.due_unsent()), 1)  # still waiting

    def test_failed_sends_retry_then_stop(self):
        rid = data.add_reminder(self._app(), preset="tomorrow")
        data._edit_rem(rid, due="2020-01-01T07:00:00Z")
        notify.add_subscription(SUB)
        with mock.patch.object(notify, "webpush", side_effect=notify.WebPushException("boom")):
            for _ in range(7):
                notify.check_due()
        self.assertEqual(data.due_unsent(), [])  # gave up after 5 tries, still shown in the app
        self.assertEqual(data.due_count(), 1)

    def test_gone_subscription_is_removed(self):
        notify.add_subscription(SUB)
        resp = mock.Mock(status_code=410)
        with mock.patch.object(notify, "webpush", side_effect=notify.WebPushException("gone", response=resp)):
            notify.send({"title": "x"})
        self.assertEqual(notify.subscription_count(), 0)


class Push(Base):
    def hdr(self):
        return {"X-CSRF-Token": self.tok}

    def test_subscribe_needs_csrf_and_a_known_push_service(self):
        self.assertEqual(self.c.post("/push/subscribe", json=SUB).status_code, 400)
        bad = {**SUB, "endpoint": "https://169.254.169.254/x"}
        self.assertEqual(self.c.post("/push/subscribe", json=bad, headers=self.hdr()).status_code, 400)
        http = {**SUB, "endpoint": "http://fcm.googleapis.com/x"}
        self.assertEqual(self.c.post("/push/subscribe", json=http, headers=self.hdr()).status_code, 400)
        self.assertEqual(self.c.post("/push/subscribe", json=SUB, headers=self.hdr()).status_code, 200)
        self.assertEqual(notify.subscription_count(), 1)
        self.c.post("/push/unsubscribe", json={"endpoint": SUB["endpoint"]}, headers=self.hdr())
        self.assertEqual(notify.subscription_count(), 0)

    def test_test_push_and_files(self):
        self.assertEqual(self.c.post("/push/test", headers=self.hdr()).status_code, 400)
        notify.add_subscription(SUB)
        appmod._last_test[0] = 0
        with mock.patch.object(notify, "webpush"):
            self.assertEqual(self.c.post("/push/test", headers=self.hdr()).get_json()["sent"], 1)
        sw = self.c.get("/sw.js")
        self.assertEqual((sw.status_code, sw.mimetype), (200, "application/javascript"))
        self.assertEqual(self.c.get("/manifest.webmanifest").mimetype, "application/manifest+json")
        self.assertEqual(self.c.get("/static/icons/icon-192.png").status_code, 200)

    def test_public_files_work_when_login_is_on_but_pages_do_not(self):
        appmod.PASSWORD = "pw"
        c = appmod.app.test_client()
        self.assertEqual(c.get("/manifest.webmanifest").status_code, 200)
        self.assertEqual(c.get("/sw.js").status_code, 200)
        self.assertEqual(c.get("/reminders").status_code, 302)
        self.assertEqual(c.get("/notifications").status_code, 302)

    def test_pages_render(self):
        for u in ("/notifications", "/reminders"):
            self.assertEqual(self.c.get(u).status_code, 200)
        self.assertIn(notify.public_key(), self.c.get("/notifications").text)


if __name__ == "__main__":
    unittest.main()
