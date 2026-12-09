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

The app creates `instance/proofwork.sqlite3` and initializes or migrates the
schema on startup. `database.get_db(path)` opens a connection with SQLite
foreign keys enabled; use it for database access. Store password hashes in
`users.password_hash` using Flask's password hashing helpers, never plain-text
passwords.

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

## Email verification

New photographers and businesses verify their email with a six-digit code, then go straight to their dashboard with access to the marketplace. Existing accounts are marked verified during migration, and legacy account/profile approval fields are removed. Skill assessments remain a separate admin workflow and do not block account access.

Verification and password reset codes expire after 10 minutes, are stored as
password hashes, allow five attempts, and are subject to resend limits. Password
reset requests use the same response whether the email is registered or not.
Local password-reset and verification codes are printed in the running app
terminal when console email mode is active.

Email delivery uses the Python standard library. `PROOFWORK_EMAIL_MODE` accepts
`auto`, `console`, or `smtp` and defaults to `auto`. With no SMTP settings,
`auto` prints codes in the terminal; when SMTP settings are supplied, it sends
email. Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`,
`SMTP_FROM_EMAIL`, and `SMTP_USE_TLS` in the shell or deployment environment.
The [`.env.example`](.env.example) file documents the names only; it is not
loaded by the app and contains no credentials. `.env` and `.env.*` files are
ignored by Git except for that example file.

For a local demo in PowerShell, the default `auto` mode needs no setup:

```powershell
python app.py
```

For SMTP, set `PROOFWORK_EMAIL_MODE=smtp` and the SMTP variables before starting
the app. No additional packages are required.
