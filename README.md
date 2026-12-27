# Pursuit (Flask + pandas + Matplotlib)

Track jobs, scholarships, grants, visas and school applications in one place. No browser extension needed.

## Run it locally
```
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py                    # opens on http://127.0.0.1:5000
flask --app app seed             # optional: load sample data into an empty tracker
python -m unittest tests.test_smoke
```

## Your data
Everything you save lives in the `data/` folder next to `app.py` (mainly `applications.csv` and `reminders.csv`). The app prints this folder when it starts. **If you ever unzip a new version into a different folder, copy the `data/` folder across**, or your applications will seem to have vanished. Or point the app at one fixed place with `TRACKER_DATA`, e.g. `set TRACKER_DATA=E:\Personal\pursuit-data\applications.csv` on Windows.

## Where things live
| File | Job |
|---|---|
| `data.py` | pandas: load/save the CSV, validate, filter, sort, statistics, import/export |
| `charts.py` | Matplotlib: pipeline, by-type and per-month charts as embedded PNGs |
| `fetcher.py` | Autofill: reads a pasted job link's public details (safely) |
| `notify.py` | Web Push: keys, subscribed devices, sending, and the reminder checker |
| `tools/make_icons.py` | Builds every icon from one image |
| `app.py` | Flask: routes, login, CSRF protection, security headers |
| `templates/`, `static/` | The user interface |
| `data/` | Your data: `applications.csv`, `reminders.csv`, push subscriptions and the push signing key. Created on first use, ignored by Git. Back it up and never commit it. |

## Hosting it
It is safe to run on your own computer with no setup. Before putting it on the internet:
1. **Set a password:** `APP_PASSWORD="a long passphrase"`. The app refuses to listen on a public address without one.
2. **Use HTTPS** and set `TRACKER_HTTPS=1` so the login cookie is marked secure.
3. **Run one worker process** (data is a CSV file guarded by an in-process lock):
   `gunicorn -w 1 --threads 4 -b 0.0.0.0:8000 app:app`
4. **Keep `data/` on a persistent disk** (many free hosts wipe their disk on every deploy) and set `TRACKER_DATA` to its path.
5. Behind a proxy the login lockout sees the proxy's address; this is fine for one person.

This is a single-user app: everyone who knows the password shares the same data.

## Settings (environment variables)
`APP_PASSWORD`, `TRACKER_SECRET` (session key; auto-generated into `data/.secret` if unset), `TRACKER_DATA` (CSV path), `TRACKER_HTTPS`, `HOST`, `PORT`,
`TRACKER_TZ` (time zone for reminders, default `Africa/Johannesburg`), `VAPID_SUBJECT` (a contact address for push services, e.g. `mailto:you@yourdomain.com`; set a real one, Apple rejects fake ones),
`TRACKER_SCHEDULER=0` (turn off the background reminder checker).

## Reminders and push notifications
1. Open **Notifications** in the app and press **Turn on notifications** in each browser or phone you use. Then press **Send a test**.
2. Set reminders from an application's edit page or the **Reminders** page. Pick a preset or an exact date and time.
3. Every 30 seconds the server checks for due reminders and pushes them to your subscribed devices. Clicking a notification opens the Reminders page.

What to know:
- **The server must be running** when a reminder comes due. Reminders missed while it was off are sent when it starts again. If you run it on your own PC, that means your PC must be on with the app started. A host that stays on (not one that sleeps when idle) is much more reliable.
- Push needs **https**, except on `localhost`.
- **iPhone/iPad:** add the site to your Home Screen, open it from there, then turn notifications on (iOS 16.4 or later).
- Due reminders also show as a banner and a count on the Reminders link, so nothing depends on push alone.
- The server only accepts subscriptions from the browsers' own push services (Google, Mozilla, Apple, Microsoft).
- Run a **single** server process (`gunicorn -w 1`), or each worker would send its own copy of every reminder.
- `data/vapid_private.pem` is the key that lets your server send you notifications. Keep it private. If it ever leaks, delete it and re-subscribe each device.

## Icons
The app icon is built from `tools/logo.png` (your logo with the black surround cropped off and the corners rounded). To rebuild every icon, or to use a different image:
```
pip install pillow
python tools/make_icons.py tools/logo.png --bg "#1c015a"
```
That writes the favicon, the app icons, the Home Screen icon and the small notification badge into `static/icons/`. `--bg` is the solid colour behind the logo on Home Screen and maskable icons. A square PNG, at least 512 x 512, works best. Reload with Ctrl+F5. To see a new icon on a phone or installed app, remove and re-add the shortcut or reinstall the app.

## Screenshots

<img width="1352" height="633" alt="Pursuit6_redacted" src="https://github.com/user-attachments/assets/ae090856-4399-4222-a95a-17a150d3271d" />

<img width="1360" height="636" alt="Pursuit5_redacted" src="https://github.com/user-attachments/assets/9691b1a8-8741-45ab-b07a-61705f95f04a" />

<img width="1348" height="633" alt="Pursuit4_redacted" src="https://github.com/user-attachments/assets/3343ee8d-b9db-4988-b07d-8a3f7a708303" />

<img width="1342" height="507" alt="Pursuit3_redacted" src="https://github.com/user-attachments/assets/fc126584-58aa-40c7-bea8-e3706ff079e3" />

<img width="1347" height="464" alt="Pursuit2_redacted" src="https://github.com/user-attachments/assets/d043b059-00fd-443f-ad7c-873e04c7fb2d" />

<img width="1348" height="609" alt="Pursuit1_redacted" src="https://github.com/user-attachments/assets/58a9d264-2a37-4a08-832c-00deaf234e3c" />
