

# Application Tracker (Flask + pandas + Matplotlib)

Track jobs, scholarships, grants, visas and school applications in one place.

## pandas (data.py)

What we use it for: 
- All data handling: 
Reading and saving, validation, search, sorting, statistics and import.
- Why we use it: 
One tool covers dates, grouping, filtering and file import with little code.
- How we use it:
    * Load: read_csv reads everything as text, so blank dates stay blank and    nothing turns into odd values.
    * Clean: Every entry is checked on the way in (required fields, valid stage, ISO dates, link must be http or https).
    * Filter and sort: Search uses a boolean mask with str.contains. Sorting puts blank dates last and orders stages by pipeline order.
    * Statistics: value_counts().reindex gives stage and type counts, period_range builds the last six months, and subtracting dates gives days left.
   * Import: Headers like "Role" and "Company" are renamed, then duplicates are dropped by link or title plus organization.
    * Save: It writes a temporary file and swaps it in, so a crash can't corrupt your data.

- Pro's: The data is a plain CSV you can open anywhere. 
- Con's: The whole file is read on every request. That's fine for thousands of rows, but not for many users writing at once. A database such as SQLite is the upgrade.

## Matplotlib (charts.py)

- What we use it for:
The pipeline bar chart, the by-type donut and the applied-per-month chart.
- Why we use it:
Charts come straight from the pandas results in the same language, with no JavaScript library.
- How we use it:
    * Use the Agg backend, which draws without a screen.
    * Build each chart with the Figure class, not pyplot, so it's safe with several requests at once and doesn't leak memory.
    * Draw with one colour palette that matches the page.
    * Save to memory and embed as a base64 image, so there are no temporary files.
    * Return nothing for empty data, so the page shows a message instead.

- Pro's: It's consistent and easy to extend.
- Con's: The charts are static images, with no hover details, and they use a light theme only.

## Flask (app.py, templates/)

- What we use it for:
The pages: dashboard, applications list, add and edit forms, import and export, and login.
- Why we use it:
It's small and readable, uses Python only and is easy to host.
- How we use it:
    * Routes map web addresses to Python functions.
    * Jinja templates build the pages and escape all text automatically.
    * Forms follow save, redirect, then a confirmation message, so refreshing never double-saves.
    * Before every request, the login check and a CSRF token on all posts apply. Every response carries strict security headers.
    * The Add page's Autofill button calls fetcher.py.
    * Settings come from environment variables.

- Pro's: There's no build step. 
- Con's: Every action reloads the page, and the built-in dev server isn't for production, so use gunicorn (this README has the command below).


## Run it locally
```
1. To update run: python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
2. To install: pip install -r requirements.txt
3. To run: python app.py                    # opens on http://127.0.0.1:5000
4. flask --app app seed             # optional: load sample data into an empty tracker
5. To run tests: python -m unittest tests.test_smoke
```

## Where things live
| File | Job |
|---|---|
| `data.py` | pandas: load/save the CSV, validate, filter, sort, statistics, import/export |
| `charts.py` | Matplotlib: pipeline, by-type and per-month charts as embedded PNGs |
| `fetcher.py` | Autofill: reads a pasted job link's public details (safely) |
| `app.py` | Flask: routes, login, CSRF protection, security headers |
| `templates/`, `static/` | The user interface |
| `data/applications.csv` | Your data (created on first save). Back it up. |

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
`APP_PASSWORD`, `TRACKER_SECRET` (session key; auto-generated into `data/.secret` if unset), `TRACKER_DATA` (CSV path), `TRACKER_HTTPS`, `HOST`, `PORT`.

## Importing
Import a CSV or a JSON list on the Applications page. Headers like Role, Company, URL and Date applied are understood. A backup exported from the earlier browser extension also works.
