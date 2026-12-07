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
