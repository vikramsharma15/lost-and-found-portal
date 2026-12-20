# Campus Lost & Found Management Portal

Flask + Flask-SQLAlchemy (SQLite) + Jinja2 + Bootstrap 5 (bundled locally, works offline).

## Run it (Windows PowerShell, VS Code terminal)

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000

On first start the database is created in `instance/lostfound.db` and an admin is added:

| Role  | Email             | Password |
|-------|-------------------|----------|
| Admin | admin@campus.edu  | admin123 |

(Change with env vars `ADMIN_EMAIL` / `ADMIN_PASSWORD` before the first run.)

Optional sample data for your demo (3 students, 4 items, password `student123`):
```powershell
flask --app app seed-demo
```

## Notification feature

Every user gets their own notification row, so read/unread is tracked per person.

| Event | Who is notified |
|---|---|
| Someone posts a Lost / Found item | **Everyone** except the poster |
| Someone submits a claim | Admin(s) + the person who found it |
| Admin approves a claim | Claimant (collect instructions) + **everyone** ("item returned") |
| Admin rejects a claim | Claimant |
| Owner marks a lost item recovered | **Everyone** |
| Admin deletes a post | The post's owner |
| Admin announcement | **Everyone** |

- Bell icon in the navbar shows the unread count.
- The page polls `/notifications/poll` every 8 seconds, so a toast pops up and the badge updates live, with no refresh needed.
- `/notifications` lists the full history; clicking one marks it read and opens the item.

## Project structure

```
app.py            models, routes, notification logic
templates/        Jinja2 pages (base, index, item, report, admin, notifications...)
static/css, js    style.css, notify.js (live polling)
static/vendor     Bootstrap 5 + icons (local copy)
static/uploads    uploaded item photos
instance/         SQLite database (created automatically)
```

Database tables: **User**, **Item**, **Claim** (as in the synopsis) plus **Notification**.

## Security notes (good viva points)
Passwords hashed with Werkzeug, CSRF token on every POST form, uploads limited to
images under 5 MB with random filenames, admin routes protected by role check,
disabled users cannot log in.

## Deploying on Render

See `render.yaml`. In short: push the project to GitHub, create a Render **Blueprint** from the repo,
enter `ADMIN_PASSWORD` when asked, deploy. The persistent disk is mounted at `/var/data`
(`DATA_DIR`), which holds the SQLite database and uploaded photos so they survive restarts.
Persistent disks need a paid instance. For a free instance remove the `disk:` block and
`DATA_DIR`, and add `SEED_DEMO=1` (data then resets on every restart).
