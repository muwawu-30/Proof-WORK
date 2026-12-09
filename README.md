# Proof Work

Proof Work connects emerging photographers with fashion retailers looking for
photography help. This repository contains the initial Flask application.

## Run locally

Requires Python 3.10 or newer.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Then open <http://127.0.0.1:5000/>. The Flask development server is for local
development; use a production WSGI server when deploying.

The app creates `instance/proofwork.sqlite3` and initializes the schema on
startup. `database.get_db(path)` opens a connection with SQLite foreign keys
enabled; use it for database access. Store password hashes in `users.password_hash`
using Flask's password hashing helpers, never plain-text passwords.

Set a private `PROOFWORK_SECRET_KEY` environment variable before deploying; the
development fallback is not suitable for a public server. Create the first
administrator interactively with `flask --app app create-admin`.

## Current workflows

- Photographers can maintain a profile, upload portfolio images, browse and
  apply to open projects, submit completed work, and view project history.
- Fashion businesses can maintain a profile, post projects, compare applicants,
  select a photographer, review submitted work, complete projects, and exchange
  feedback.
- Administrators can record a portfolio review, practical task, mentor review,
  numeric skill rating, and recommended skill level for each photographer.
- Skill ratings come from assessments. Performance ratings come from completed
  projects and business feedback; a new photographer has no performance score
  until there is project history.

Uploaded portfolio and submission images are stored in `instance/uploads/`.
Existing SQLite databases receive additive column migrations at startup.
