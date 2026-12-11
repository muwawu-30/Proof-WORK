# ProVenEthic

ProVenEthic connects emerging photographers with small and medium fashion retailers that need photography support. Photographers build a portfolio and verified project record; retailers post opportunities and review applicants. The MVP is free to use, with any project payments agreed directly and recorded manually.

## Run locally

Requires Python 3.10 or newer.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000/>. The app initializes `instance/provenethic.sqlite3`. If the older local database exists, it is copied and migrated so current accounts and project history stay available. Uploads are stored in `instance/uploads/`.

To initialize the database explicitly, run `python init_db.py`. Add demo accounts and opportunities with `python init_db.py --seed-demo`.

## Demo data

In a second terminal, activate the environment and run:

```powershell
flask --app app seed-demo
```

Demo accounts are verified and ready to sign in. They all use `DemoPass123!`.

- Photographer: `demo.photographer@provenethic.test`
- Business: `demo.retailer@provenethic.test`
- Additional accounts: `demo.second@provenethic.test`, `demo.fashion@provenethic.test`

The command can be repeated; it does not replace existing accounts or projects.

## MVP features

- Photographer and business sign-up, email verification, login, logout, and password reset.
- Photographer and fashion business profiles, profile photos, portfolio uploads, and public-to-business photographer profiles.
- Internship, volunteer, and project opportunities with search and photography type, location, and deadline filters.
- Applications, applicant comparison, selection, work submission, completion, and project history.
- Separate mentor skill assessments and two-way project performance feedback.
- Manual agreed payment and paid-status records; no online payment processing.
- CSRF protection, password hashing, role checks, upload size limits, and a CSRF-protected admin assessment workflow.

Create an admin account from the terminal with `flask --app app create-admin`. Email verification codes print in the server terminal when console email mode is active. Email is sent through SMTP when configured. For a temporary demo without email delivery, set `PROVENETHIC_SKIP_EMAIL_VERIFICATION=true`; new sign-ups then go straight to their role dashboard.

## Configuration

The app always runs with debug off. Local development generates a random secret when `PROVENETHIC_SECRET_KEY` is unset. Set `PROVENETHIC_ENV=production` and provide a private secret before deploying; production startup fails if the secret is missing. `PROVENETHIC_EMAIL_MODE` accepts `auto`, `console`, or `smtp` and defaults to `auto`. In `auto` mode, codes print to the terminal unless SMTP settings are present. Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, and `SMTP_USE_TLS` to send email. `PROVENETHIC_DATABASE` can override the default SQLite path. Copy [`.env.example`](.env.example) to `.env` to set local environment values; `.env` is read at startup and ignored by Git.

For PythonAnywhere setup, see [DEPLOY.md](DEPLOY.md). The repository includes `wsgi.py`, which exposes the application as `application` for PythonAnywhere's WSGI server.

Run the automated checks with:

```powershell
python -m unittest discover -s tests -v
```

The Flask development server is intended for local demos. Use a production WSGI server and a secure secret key for deployment.
