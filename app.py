"""Stereoscopus — in-house festival CMS.

Run:   python app.py            (development server on http://127.0.0.1:5000)
CLI:   flask --app app init-db  (create tables + first admin, and run seed.py if there is one)
Settings: .env (see .env.example)
"""
import os
import secrets

import click
from flask import Flask, g, render_template
from werkzeug.security import generate_password_hash

import core

BASE = os.path.dirname(os.path.abspath(__file__))


def load_env(path=os.path.join(BASE, ".env")):
    """Read KEY=value lines; variables already set in the environment win. Empty values are ignored."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            key, sep, val = line.strip().partition("=")
            key, val = key.strip(), val.strip()
            if not sep or key.startswith("#"):
                continue
            if len(val) > 1 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            if val:
                os.environ.setdefault(key, val)


load_env()


def create_app():
    app = Flask(__name__, instance_path=os.environ.get("STEREOSCOPUS_DATA", os.path.join(BASE, "instance")))
    os.makedirs(app.instance_path, exist_ok=True)

    key_file = os.path.join(app.instance_path, "secret_key")
    if not os.path.exists(key_file):
        with open(key_file, "w") as fh:
            fh.write(secrets.token_hex(32))
    with open(key_file) as fh:
        secret = fh.read().strip()

    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", secret),
        DATABASE=os.path.join(app.instance_path, "stereoscopus.sqlite3"),
        UPLOAD_FOLDER=os.path.join(app.instance_path, "uploads"),
        MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_MB", "2048")) * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SECURE_COOKIES") == "1",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 14,
    )
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    app.teardown_appcontext(core.close_db)

    # schema.sql only contains CREATE ... IF NOT EXISTS, so this adds new tables to an existing database
    if os.path.exists(app.config["DATABASE"]):
        with app.app_context(), open(os.path.join(BASE, "schema.sql")) as fh:
            core.get_db().executescript(fh.read())
            core.upgrade_partners()
            core.upgrade_svgs()

    @app.before_request
    def _before():
        core.load_user()
        core.check_csrf()

    from public import bp as public_bp
    from admin import bp as admin_bp
    app.register_blueprint(public_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")

    app.jinja_env.filters.update(
        md=core.render_md, md_inline=core.render_md_inline, date=core.fmt_date, size=core.human_size,
    )
    app.jinja_env.globals.update(
        csrf_token=core.csrf_token, media_url=core.media_url, media_srcset=core.media_srcset, get_media=core.get_media,
        setting=core.setting, editor_html=core.editor_html, MEDIA_SIZES=core.MEDIA_SIZES, PARTNER_ROLES=core.PARTNER_ROLES, embed_url=core.embed_url, names=core.names,
    )

    @app.context_processor
    def _ctx():
        try:
            editions = core.q("SELECT year, numeral, status FROM editions ORDER BY year DESC")
            site_pages = core.q("SELECT slug, title FROM pages WHERE edition_id IS NULL AND in_nav=1 AND published=1 ORDER BY sort")
        except Exception:
            editions, site_pages = [], []
        return {"all_editions": editions, "site_pages": site_pages, "user": g.get("user")}

    @app.errorhandler(404)
    def _404(e):
        return render_template("error.html", code=404, msg="Not found."), 404

    @app.errorhandler(403)
    def _403(e):
        return render_template("error.html", code=403, msg="You do not have permission to do that."), 403

    @app.errorhandler(400)
    def _400(e):
        return render_template("error.html", code=400, msg=getattr(e, "description", "Bad request.")), 400

    @app.errorhandler(413)
    def _413(e):
        return render_template("error.html", code=413, msg="File too large."), 413

    # ------------------------------------------------------------------ CLI
    @app.cli.command("init-db")
    @click.option("--no-seed", is_flag=True, help="Only create tables and the admin account.")
    def init_db(no_seed):
        """Create tables and the first admin account, and run seed.py if there is one."""
        db = core.get_db()
        with open(os.path.join(BASE, "schema.sql")) as fh:
            db.executescript(fh.read())
        db.commit()
        ensure_admin()
        # seed.py (private prefill) is not in the repository
        if not no_seed and os.path.exists(os.path.join(BASE, "seed.py")):
            import seed
            seed.run()
        click.echo("Database ready at " + app.config["DATABASE"])

    @app.cli.command("create-user")
    @click.argument("email")
    @click.argument("password")
    @click.option("--name", default="")
    @click.option("--role", type=click.Choice(["admin", "editor"]), default="editor")
    def create_user(email, password, name, role):
        """Create (or reset) a user from the command line."""
        row = core.q("SELECT id FROM users WHERE email=?", (email,), one=True)
        if row:
            core.ex("UPDATE users SET password_hash=?, role=?, active=1 WHERE id=?",
                    (generate_password_hash(password), role, row["id"]))
            click.echo("Updated " + email)
        else:
            core.ex("INSERT INTO users (email, name, password_hash, role) VALUES (?,?,?,?)",
                    (email, name, generate_password_hash(password), role))
            click.echo("Created " + email)

    return app


def ensure_admin():
    """Create the first admin from ADMIN_EMAIL / ADMIN_PASSWORD (.env)."""
    email, pw = os.environ.get("ADMIN_EMAIL", "").strip(), os.environ.get("ADMIN_PASSWORD", "")
    name = os.environ.get("ADMIN_NAME", "")
    if not email or len(pw) < 8:
        if not core.q("SELECT id FROM users", one=True):
            click.echo("No admin account created: set ADMIN_EMAIL and ADMIN_PASSWORD (min. 8 characters) in .env "
                       "and run init-db again, or use:  flask --app app create-user EMAIL PASSWORD --role admin")
        return
    if not core.q("SELECT id FROM users WHERE email=?", (email,), one=True):
        core.ex("INSERT INTO users (email, name, password_hash, role) VALUES (?,?,?, 'admin')",
                (email, name, generate_password_hash(pw)))


app = create_app()

if __name__ == "__main__":
    with app.app_context():
        if not os.path.exists(app.config["DATABASE"]):
            print("No database yet — run:  flask --app app init-db")
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", host=os.environ.get("HOST", "127.0.0.1"),
            port=int(os.environ.get("PORT", "5000")))
