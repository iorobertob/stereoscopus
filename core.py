"""Shared helpers: database, auth, markdown rendering, media storage."""
import functools
import mimetypes
import os
import re
import secrets
import sqlite3
import unicodedata
import uuid
from datetime import date, datetime

import markdown as _md
from flask import abort, current_app, g, redirect, request, session, url_for
from markupsafe import Markup, escape

try:
    from PIL import Image, ImageOps
except ImportError:  # Pillow is optional; without it images are served untouched
    Image = None

# --------------------------------------------------------------------------- db

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def q(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def ex(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


def setting(key, default=""):
    row = q("SELECT value FROM settings WHERE key=?", (key,), one=True)
    return row["value"] if row else default


def log(action, target=""):
    uid = g.user["id"] if g.get("user") else None
    ex("INSERT INTO activity (user_id, action, target) VALUES (?,?,?)", (uid, action, target))


# ------------------------------------------------------------------------ text

def slugify(text, fallback="item"):
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:80] or fallback


def unique_slug(table, base, scope_sql="", scope_args=(), exclude_id=None):
    slug, n = base, 2
    while True:
        sql = f"SELECT id FROM {table} WHERE slug=? {scope_sql}"
        row = q(sql, (slug, *scope_args), one=True)
        if not row or row["id"] == exclude_id:
            return slug
        slug = f"{base}-{n}"
        n += 1


_SHORTCODE = re.compile(r"\[\[media:(\d+)([^\]]*)\]\]")
_TOKEN = re.compile(r"(?:<p>\s*)?xmediax(\d+)x(?:\s*</p>)?")
# (code used in the shortcode, label in the editor). "" = full width of the text column.
MEDIA_SIZES = [("xs", "XS"), ("s", "S"), ("small", "M"), ("medium", "L"), ("", "full"), ("wide", "wide")]


def clean_url(url):
    """Only http(s) links; a bare domain such as 'arka.lt' gets https:// in front."""
    url = (url or "").strip()
    if not url:
        return ""
    if not re.match(r"[a-z][a-z0-9+.-]*:", url, re.I):
        url = "https://" + url.lstrip("/")
    return url if re.match(r"https?://[^\s\]<>\"]+$", url, re.I) else ""


def _shortcode_parts(raw):
    size = link = ""
    for tok in raw.split():
        if tok.startswith("link="):
            link = clean_url(tok[5:])
        elif tok in dict(MEDIA_SIZES):
            size = tok
    return size, link


def _render(text, extensions, template):
    """Markdown -> HTML, with [[media:ID size link=URL]] shortcodes rendered by `template`."""
    found = []

    def stash(m):  # keep shortcodes away from Markdown, which would mangle the links in them
        found.append((int(m.group(1)), *_shortcode_parts(m.group(2))))
        return f"xmediax{len(found) - 1}x"

    html = _md.markdown(_SHORTCODE.sub(stash, text), extensions=extensions, output_format="html")

    def repl(m):
        if int(m.group(1)) >= len(found):
            return m.group(0)
        mid, size, link = found[int(m.group(1))]
        row = q("SELECT * FROM media WHERE id=?", (mid,), one=True)
        if not row or not can_see_media(row):
            return ""
        return current_app.jinja_env.get_template(template).render(m=row, size=size, link=link)

    return Markup(_TOKEN.sub(repl, html))


def render_md(text):
    """Public rendering. Sizes: see MEDIA_SIZES; link=https://... makes an image a link."""
    return _render(text, ["extra", "sane_lists", "smarty"], "_media_embed.html") if text else Markup("")


def render_md_inline(text):
    """For one-line texts (summaries) that sit inside a <p>: no wrapping paragraph."""
    html = str(render_md(text)).strip()
    return Markup(re.sub(r"</p>\s*<p>", "<br>", html).replace("<p>", "").replace("</p>", ""))


def editor_html(text, mode="full"):
    """HTML loaded into the visual editor (static/js/editor.js turns it back into Markdown)."""
    ext = ["extra", "sane_lists"] + (["nl2br"] if mode == "notes" else [])
    return _render(text, ext, "admin/_editor_media.html") if text else Markup("")


# ----------------------------------------------------------------------- dates

def parse_date(s):
    try:
        return datetime.strptime(s, "%Y-%m-%d").date() if s else None
    except ValueError:
        return None


def fmt_date(s, pattern="%a %d %b"):
    d = parse_date(s) if isinstance(s, str) else s
    return d.strftime(pattern) if d else ""


# ------------------------------------------------------------------------ auth

def load_user():
    g.user = None
    uid = session.get("uid")
    if uid:
        g.user = q("SELECT * FROM users WHERE id=? AND active=1", (uid,), one=True)
        if g.user is None:
            session.pop("uid", None)


def login_required(view):
    @functools.wraps(view)
    def wrapped(*a, **kw):
        if not g.user:
            return redirect(url_for("public.login", next=request.full_path))
        return view(*a, **kw)
    return wrapped


def admin_required(view):
    @functools.wraps(view)
    def wrapped(*a, **kw):
        if not g.user:
            return redirect(url_for("public.login", next=request.full_path))
        if g.user["role"] != "admin":
            abort(403)
        return view(*a, **kw)
    return wrapped


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def check_csrf():
    if request.method == "POST":
        sent = request.form.get("_csrf") or request.headers.get("X-CSRF")
        if not sent or sent != session.get("csrf"):
            abort(400, "Invalid or expired form token. Reload the page and try again.")


# ----------------------------------------------------------------------- media

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".svg"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".ogv"}
AUDIO_EXT = {".mp3", ".wav", ".aif", ".aiff", ".flac", ".ogg", ".m4a", ".aac", ".opus"}
DOC_EXT = {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".pages", ".xlsx", ".csv", ".zip"}
THUMB_WIDTHS = (400, 800, 1600, 2400)


def is_svg(filename):
    return (filename or "").lower().endswith(".svg")


def mime_for(filename):
    return "image/svg+xml" if is_svg(filename) else mimetypes.guess_type(filename)[0] or "application/octet-stream"


def svg_size(path):
    """Proportions of an SVG from its viewBox (or width / height), as if it were 1600px wide. Read as plain text, never parsed as XML."""
    with open(path, encoding="utf-8", errors="ignore") as fh:
        tag = re.search(r"<(?:\w+:)?svg\b[^>]*>", fh.read(200_000))
    if not tag:
        return None, None
    num = r"\s*([\d.]+(?:e[+-]?\d+)?)"
    box = re.search(r"""\sviewBox\s*=\s*["']\s*[-+\d.e]+[\s,]+[-+\d.e]+[\s,]+([\d.e+-]+)[\s,]+([\d.e+-]+)""", tag[0])
    if box:
        size = box.groups()
    else:
        size = [m and m[1] for m in (re.search(rf"""\s{k}\s*=\s*["']{num}(?!\s*%|[\d.])""", tag[0]) for k in ("width", "height"))]
    try:
        w, h = float(size[0]), float(size[1])
        return (1600, max(1, round(1600 * h / w))) if w > 0 and h > 0 else (None, None)
    except (TypeError, ValueError, OverflowError):
        return None, None


def image_size(path):
    if is_svg(path):
        return svg_size(path)
    if Image is None:
        return None, None
    try:
        with Image.open(path) as im:
            return ImageOps.exif_transpose(im).size
    except Exception:
        return None, None


def kind_for(filename):
    ext = os.path.splitext(filename.lower())[1]
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in DOC_EXT:
        return "document"
    return "other"


def upload_dir():
    return current_app.config["UPLOAD_FOLDER"]


def _safe_name(name):
    base, ext = os.path.splitext(name)
    return (slugify(base, "file")[:50] + ext.lower()) if ext else slugify(base, "file")


def _store(src_name, writer, edition_id, **meta):
    """writer(path) writes the file to disk. Returns new media id."""
    ed = q("SELECT year FROM editions WHERE id=?", (edition_id,), one=True) if edition_id else None
    sub = str(ed["year"]) if ed else "common"
    os.makedirs(os.path.join(upload_dir(), sub), exist_ok=True)
    rel = f"{sub}/{uuid.uuid4().hex[:8]}-{_safe_name(src_name)}"
    path = os.path.join(upload_dir(), rel)
    writer(path)
    kind = kind_for(src_name)
    width, height = image_size(path) if kind == "image" else (None, None)
    mime = mime_for(src_name)
    uid = g.user["id"] if g.get("user") else None
    return ex(
        """INSERT INTO media (edition_id, filename, original_name, mime, kind, size, width, height,
             title, caption, credit, tags, phase, public, uploaded_by)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (edition_id, rel, src_name, mime, kind, os.path.getsize(path), width, height,
         meta.get("title", ""), meta.get("caption", ""), meta.get("credit", ""), meta.get("tags", ""),
         meta.get("phase", "asset"), 1 if meta.get("public", True) else 0, uid),
    )


def save_upload(file_storage, edition_id, **meta):
    name = os.path.basename(file_storage.filename or "upload")
    return _store(name, file_storage.save, edition_id, **meta)


def import_file(path, edition_id, **meta):
    import shutil
    return _store(os.path.basename(path), lambda dst: shutil.copyfile(path, dst), edition_id, **meta)


def replace_media_file(m, file_storage):
    """Swap the file of a media record; the new one may be another format (PNG to SVG)."""
    name = os.path.basename(file_storage.filename)
    rel = f"{os.path.dirname(m['filename'])}/{uuid.uuid4().hex[:8]}-{_safe_name(name)}"
    path = os.path.join(upload_dir(), rel)
    file_storage.save(path)
    delete_media_files(m)
    width, height = image_size(path) if m["kind"] == "image" else (None, None)
    ex("UPDATE media SET filename=?, original_name=?, mime=?, size=?, width=?, height=? WHERE id=?",
       (rel, name, mime_for(name), os.path.getsize(path), width, height, m["id"]))


def upgrade_svgs():
    """SVGs uploaded before they counted as images were stored as 'other'."""
    for m in q("SELECT id, filename FROM media WHERE kind='other' AND lower(filename) LIKE '%.svg'"):
        path = os.path.join(upload_dir(), m["filename"])
        width, height = svg_size(path) if os.path.exists(path) else (None, None)
        ex("UPDATE media SET kind='image', mime='image/svg+xml', width=?, height=? WHERE id=?", (width, height, m["id"]))


def delete_media_files(m):
    if m["filename"]:
        for p in [os.path.join(upload_dir(), m["filename"])] + [
            os.path.join(upload_dir(), "_cache", f"{m['id']}-{w}.jpg") for w in THUMB_WIDTHS
        ]:
            if os.path.exists(p):
                os.remove(p)


def thumb_path(m, width):
    """Return a cached resized JPEG for an image, generating it on first request."""
    src = os.path.join(upload_dir(), m["filename"])
    if Image is None:
        return src
    cache = os.path.join(upload_dir(), "_cache")
    os.makedirs(cache, exist_ok=True)
    dst = os.path.join(cache, f"{m['id']}-{width}.jpg")
    if not os.path.exists(dst) or os.path.getmtime(dst) < os.path.getmtime(src):
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, "white")
                bg.paste(im, mask=im.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
            if im.width > width:
                im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
            im.save(dst, "JPEG", quality=85, optimize=True, progressive=True)
    return dst


def can_see_media(m):
    return bool(m["public"]) or bool(g.get("user"))


def media_url(m, w=None):
    if m is None:
        return ""
    if m["kind"] == "link":
        return m["external_url"]
    if w and m["kind"] == "image" and not is_svg(m["filename"]):  # an SVG is sharp at any size
        return url_for("public.media_file", mid=m["id"], w=w)
    return url_for("public.media_file", mid=m["id"])


def media_srcset(m):
    """Resized versions of an image for srcset, so phones don't load desktop files."""
    if m["kind"] != "image" or not m["width"] or is_svg(m["filename"]):
        return ""
    out = []
    for w in THUMB_WIDTHS:
        out.append(f"{media_url(m, w)} {min(w, m['width'])}w")  # thumbnails are never enlarged
        if w >= m["width"]:
            break
    return ", ".join(out)


def get_media(mid):
    return q("SELECT * FROM media WHERE id=?", (mid,), one=True) if mid else None


def linked_media(target_type, target_id, phase=None, kind=None, public_only=False):
    sql = """SELECT m.*, l.sort AS link_sort FROM media m JOIN media_links l ON l.media_id=m.id
             WHERE l.target_type=? AND l.target_id=?"""
    args = [target_type, target_id]
    if phase:
        sql += " AND m.phase=?"
        args.append(phase)
    if kind:
        sql += " AND m.kind=?"
        args.append(kind)
    if public_only:
        sql += " AND m.public=1"
    sql += " ORDER BY l.sort, m.id"
    return q(sql, args)


def link_media(media_id, target_type, target_id):
    n = q("SELECT COUNT(*) c FROM media_links WHERE target_type=? AND target_id=?",
          (target_type, target_id), one=True)["c"]
    ex("INSERT OR IGNORE INTO media_links (media_id, target_type, target_id, sort) VALUES (?,?,?,?)",
       (media_id, target_type, target_id, n))


_YT = re.compile(r"(?:youtube\.com/watch\?v=|youtu\.be/)([\w-]{6,})")
_VIMEO = re.compile(r"vimeo\.com/(\d+)")


def embed_url(url):
    if not url:
        return None
    m = _YT.search(url)
    if m:
        return f"https://www.youtube-nocookie.com/embed/{m.group(1)}"
    m = _VIMEO.search(url)
    if m:
        return f"https://player.vimeo.com/video/{m.group(1)}"
    return None


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# ----------------------------------------------------------------- editions

def current_edition():
    ed = q("SELECT * FROM editions WHERE status='current' ORDER BY year DESC LIMIT 1", one=True)
    if not ed:
        ed = q("SELECT * FROM editions WHERE status!='draft' ORDER BY year DESC LIMIT 1", one=True)
    return ed


def visible_edition(year):
    ed = q("SELECT * FROM editions WHERE year=?", (year,), one=True)
    if not ed or (ed["status"] == "draft" and not g.get("user")):
        abort(404)
    return ed


def people_for(table, key, obj_id):
    return q(
        f"""SELECT p.* FROM people p JOIN {table} x ON x.person_id=p.id
            WHERE x.{key}=? ORDER BY x.sort, p.sort_name, p.name""",
        (obj_id,),
    )


# role: (name in the admin, heading for one, heading for several), in the order shown on the site
PARTNER_ROLES = {
    "organizer": ("organizer", "organizer", "organizers"),
    "partner": ("partner", "partners", "partners"),
    "funder": ("sponsor", "sponsor", "sponsors"),
}


def upgrade_partners():
    """Databases from before 'organizer' only accept partner | funder: rebuild the table without that check."""
    row = q("SELECT sql FROM sqlite_master WHERE type='table' AND name='partners'", one=True)
    if not row or "CHECK" not in row["sql"]:
        return
    get_db().executescript("""
        BEGIN IMMEDIATE;
        CREATE TABLE partners_new (
          id            INTEGER PRIMARY KEY,
          edition_id    INTEGER NOT NULL REFERENCES editions(id) ON DELETE CASCADE,
          role          TEXT NOT NULL DEFAULT 'partner',
          name          TEXT NOT NULL DEFAULT '',
          url           TEXT NOT NULL DEFAULT '',
          logo_media_id INTEGER REFERENCES media(id) ON DELETE SET NULL,
          sort          INTEGER NOT NULL DEFAULT 0
        );
        INSERT INTO partners_new (id, edition_id, role, name, url, logo_media_id, sort)
          SELECT id, edition_id, role, name, url, logo_media_id, sort FROM partners;
        DROP TABLE partners;
        ALTER TABLE partners_new RENAME TO partners;
        COMMIT;""")


def partners_for(edition_id):
    return q("SELECT * FROM partners WHERE edition_id=? ORDER BY sort, id", (edition_id,))


def names(people):
    return ", ".join(p["name"] for p in people)


def today_iso():
    return date.today().isoformat()
