"""Application entry point for Proof Work."""

from pathlib import Path

from flask import Flask, render_template

from database import init_db


def create_app() -> Flask:
    """Create and configure the Flask application."""
    app = Flask(__name__)
    app.config.setdefault("DATABASE", str(Path(app.instance_path) / "proofwork.sqlite3"))
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    init_db(app.config["DATABASE"])

    @app.get("/")
    def home() -> str:
        return render_template("index.html")

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
