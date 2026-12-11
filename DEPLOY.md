# Deploy ProVenEthic to PythonAnywhere (free account)

These steps use PythonAnywhere's manual web app setup for an existing Flask project. The account's Python version and the virtualenv's Python version must match. The [PythonAnywhere Flask guide](https://help.pythonanywhere.com/pages/Flask/) shows the current Web tab and WSGI flow.

## 1. Create the web app

Create a PythonAnywhere account, open the **Web** tab, and add a web app. Choose **Manual configuration** and a Python version offered in your account. Do not choose the Flask quickstart: this repository already contains the Flask app.

## 2. Clone the repository

Open a **Bash console** and run:

```bash
cd ~
git clone https://github.com/muwawu-30/Proof-WORK.git ProVenEthic
cd ~/ProVenEthic
```

The folder name is case-sensitive on PythonAnywhere and is used in the WSGI configuration below.

## 3. Create a virtualenv and install the requirements

Replace `3.13` below with the Python version you selected in the Web tab, if different.

```bash
mkvirtualenv --python=/usr/bin/python3.13 provenethic-venv
workon provenethic-venv
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If the virtualenv already exists, just run `workon provenethic-venv` and the `pip install` command. In the Web tab, set the **Virtualenv** field to the path printed for that environment, usually `/home/yourusername/.virtualenvs/provenethic-venv`.

## 4. Set the environment variables

Create a private `.env` file in `~/ProVenEthic` using PythonAnywhere's **Files** tab. Copy the contents of `.env.example`, then set at least `PROVENETHIC_ENV=production` and a strong, private `PROVENETHIC_SECRET_KEY`.

Generate a key in the Bash console with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Paste the result as the value of `PROVENETHIC_SECRET_KEY` in `.env`. Do not put this key in Git or share it. A production app will refuse to start without it.

For a demo on the free account, set:

```dotenv
PROVENETHIC_ENV=production
PROVENETHIC_SECRET_KEY=
PROVENETHIC_EMAIL_MODE=auto
PROVENETHIC_SKIP_EMAIL_VERIFICATION=true
PROVENETHIC_DATABASE=
SMTP_HOST=
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM_EMAIL=
SMTP_USE_TLS=true
```

Paste the generated key after `PROVENETHIC_SECRET_KEY=`. Do not leave it blank; production startup fails if the secret is missing. Restrict the file to your account from the Bash console with `chmod 600 ~/ProVenEthic/.env`. `PROVENETHIC_SKIP_EMAIL_VERIFICATION=true` makes demo sign-ups go straight to their dashboards. Turn it off only after email delivery has been verified. PythonAnywhere free accounts limit outbound internet to an allowlist, so an external SMTP server may not be reachable; `auto` mode prints codes to the app log when SMTP is not configured. See [PythonAnywhere's free-account internet restrictions](https://help.pythonanywhere.com/pages/403ForbiddenError/) and [environment variable guide](https://help.pythonanywhere.com/pages/EnvironmentVariables/).

The `.env` file is ignored by Git. Importing `wsgi.py` imports `app.py`, which loads `.env` before creating the Flask application. `init_db.py` uses the same app startup path.

## 5. Initialize the SQLite database

From `~/ProVenEthic`, with the virtualenv active, run:

```bash
python init_db.py
```

This creates or migrates `instance/provenethic.sqlite3`. To add sample photographer and retailer accounts, opportunities, and completed project history, run instead:

```bash
python init_db.py --seed-demo
```

Seeding is optional and repeatable. All seeded accounts use `DemoPass123!`; use the demo option only when you want those accounts on the deployed site.

## 6. Configure the WSGI file

In the Web tab, open the **WSGI configuration file** link. Replace its contents with these lines. They assume the repository folder is exactly `~/ProVenEthic`:

```python
import os
import sys

project_home = os.path.expanduser("~/ProVenEthic")
if project_home not in sys.path:
    sys.path.insert(0, project_home)

from wsgi import application
```

The WSGI file imports `wsgi.py`, which exposes the Flask app as `application`. Do not call `app.run()` from the WSGI file. PythonAnywhere runs the WSGI app for you. See [PythonAnywhere's Flask WSGI instructions](https://help.pythonanywhere.com/pages/Flask/#configuring-the-wsgi-file).

## 7. Reload and check the site

Return to the Web tab and press **Reload**. Open the site URL and check the home page, About page, and sign-up form. With demo verification enabled, create a photographer or business account and confirm it opens the correct dashboard without needing an email code.

If the site does not load, check the **Error log** link on the Web tab first. Common causes are a wrong repository path in the WSGI file, a virtualenv using a different Python version, missing packages, or a missing production secret.

## 8. Update the deployment later

In a Bash console:

```bash
cd ~/ProVenEthic
workon provenethic-venv
git pull origin master
python -m pip install -r requirements.txt
python init_db.py
```

Then press **Reload** on the Web tab. Back up `instance/provenethic.sqlite3` and `instance/uploads/` before changing or replacing local data.

PythonAnywhere currently lists one web app, one worker, 512 MiB of disk, and a one-month expiry for free accounts. Keep demo uploads modest and check the account dashboard for current limits. See [PythonAnywhere free account features](https://help.pythonanywhere.com/pages/FreeAccountsFeatures/).
