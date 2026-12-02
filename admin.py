"""Admin back-office: editions, works, events, people, pages, media, users."""
import io
import os
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.security import generate_password_hash

from core import (admin_required, clean_url, delete_media_files, editor_html, ex, get_media, human_size, kind_for, link_media,
                  linked_media, log, login_required, media_url, partners_for, people_for, q, save_upload, slugify,
                  unique_slug)

bp = Blueprint("admin", __name__)

EVENT_KINDS = ["opening", "talk", "listening", "walk", "concert", "performance", "workshop", "screening", "other"]

# Field spec: (name, label, type, help)
# types: text, textarea, md (all three text boxes use the visual editor, see templates/admin/_editor.html), select:<opts>, date, time, check, number, people, private, url, color
ENTITIES = {
    "works": {
        "label": "Works", "singular": "work", "table": "works", "scoped": True, "people_table": "work_people",
        "people_key": "work_id", "target": "work", "order": "sort, room, title",
        "list_cols": [("room", "room"), ("title", "title"), ("_people", "artists")],
        "fields": [
            ("title", "Title", "text", ""),
            ("title_note", "Title note", "text", "e.g. 'Working title' or '(title tbc)'"),
            ("_people", "Artists", "people", "Who made the work"),
            ("room", "Room / code", "text", "Short code shown in lists, e.g. A, B.1, E"),
            ("location", "Location", "text", "e.g. Room A · ground floor"),
            ("medium", "Medium", "text", "e.g. Ultrasonic transducers, metal plate"),
            ("year", "Year", "text", ""),
            ("summary", "Short summary", "textarea", "One or two lines for lists and the programme"),
            ("description_md", "Description", "md", ""),
            ("documentation_md", "Documentation notes", "md", "Post-facto text: how the work was shown, reception, process"),
            ("technical_private", "Technical needs (private)", "private", "Only visible in the admin"),
            ("sort", "Sort order", "number", ""),
            ("published", "Published", "check", ""),
            ("slug", "URL slug", "text", "Leave empty to generate from the title"),
        ],
    },
    "events": {
        "label": "Programme", "singular": "event", "table": "events", "scoped": True, "people_table": "event_people",
        "people_key": "event_id", "target": "event", "order": "date, start_time, sort",
        "list_cols": [("date", "date"), ("start_time", "time"), ("kind", "kind"), ("title", "title"), ("_people", "with")],
        "fields": [
            ("title", "Title", "text", ""),
            ("kind", "Kind", "select:" + ",".join(EVENT_KINDS), ""),
            ("_people", "Participants", "people", ""),
            ("credit_line", "Credit line", "text", "Overrides the names shown, e.g. 'Nojus Arbačiauskas et al.'"),
            ("date", "Date", "date", ""),
            ("start_time", "Start", "time", ""),
            ("end_time", "End", "time", ""),
            ("location", "Location", "text", ""),
            ("summary", "Short summary", "textarea", ""),
            ("description_md", "Description", "md", ""),
            ("documentation_md", "Documentation notes", "md", "Post-facto: recordings, notes, reception"),
            ("technical_private", "Technical needs (private)", "private", ""),
            ("sort", "Sort order", "number", ""),
            ("published", "Published", "check", ""),
            ("slug", "URL slug", "text", ""),
        ],
    },
    "pages": {
        "label": "Pages & texts", "singular": "page", "table": "pages", "scoped": True, "target": "page",
        "order": "sort, title", "list_cols": [("title", "title"), ("slug", "slug"), ("in_nav", "in menu")],
        "fields": [
            ("title", "Title", "text", ""),
            ("_scope", "Belongs to", "scope", "Festival-wide pages (e.g. About) are shown in every edition"),
            ("body_md", "Text", "md", ""),
            ("in_nav", "Show in menu", "check", ""),
            ("sort", "Sort order", "number", ""),
            ("published", "Published", "check", ""),
            ("slug", "URL slug", "text", ""),
        ],
    },
    "people": {
        "label": "People", "singular": "person", "table": "people", "scoped": False, "target": "person",
        "order": "sort_name, name", "list_cols": [("name", "name"), ("country", "country"), ("affiliation", "affiliation")],
        "fields": [
            ("name", "Name", "text", ""),
            ("sort_name", "Sort name", "text", "e.g. surname first, for alphabetical lists"),
            ("country", "Country", "text", "Two-letter code or short label"),
            ("affiliation", "Affiliation", "text", ""),
            ("website", "Website", "url", ""),
            ("bio_md", "Biography", "md", ""),
            ("contact_private", "Contact (private)", "private", "Email, phone — never shown publicly"),
            ("notes_private", "Internal notes (private)", "private", "Fees, travel, agreements…"),
            ("slug", "URL slug", "text", ""),
        ],
    },
}


# ---------------------------------------------------------------- helpers

def admin_edition():
    """The edition currently being edited in the admin (stored in the session)."""
    ed = None
    if session.get("ed_id"):
        ed = q("SELECT * FROM editions WHERE id=?", (session["ed_id"],), one=True)
    if not ed:
        ed = q("SELECT * FROM editions ORDER BY status='current' DESC, year DESC LIMIT 1", one=True)
        if ed:
            session["ed_id"] = ed["id"]
    return ed


@bp.before_request
@login_required
def _guard():
    g.ed = admin_edition()


@bp.context_processor
def _ctx():
    return {"aed": g.get("ed"), "editions": q("SELECT * FROM editions ORDER BY year DESC"),
            "ENTITIES": ENTITIES}


def all_people():
    return q("SELECT id, name, country FROM people ORDER BY sort_name, name")


def edition_media_choices(kind=None):
    sql = "SELECT * FROM media WHERE (edition_id=? OR edition_id IS NULL)"
    args = [g.ed["id"] if g.ed else 0]
    if kind:
        sql += " AND kind=?"
        args.append(kind)
    return q(sql + " ORDER BY id DESC", args)


def form_value(ftype, name):
    if ftype == "check":
        return 1 if request.form.get(name) else 0
    if ftype == "number":
        try:
            return int(request.form.get(name) or 0)
        except ValueError:
            return 0
    v = request.form.get(name, "")
    return v.strip() if ftype in ("text", "url", "date", "time", "color") else v.replace("\r\n", "\n")


def save_people(cfg, obj_id):
    ids = [int(x) for x in request.form.getlist("people") if x.isdigit()]
    new = request.form.get("new_people", "").strip()
    for nm in [n.strip() for n in new.replace("\n", ",").split(",") if n.strip()]:
        existing = q("SELECT id FROM people WHERE name=?", (nm,), one=True)
        if existing:
            ids.append(existing["id"])
        else:
            pid = ex("INSERT INTO people (slug, name, sort_name) VALUES (?,?,?)",
                     (unique_slug("people", slugify(nm)), nm, nm.split()[-1] + " " + nm))
            ids.append(pid)
    ex(f"DELETE FROM {cfg['people_table']} WHERE {cfg['people_key']}=?", (obj_id,))
    seen = []
    for i, pid in enumerate(ids):
        if pid not in seen:
            seen.append(pid)
            ex(f"INSERT INTO {cfg['people_table']} ({cfg['people_key']}, person_id, sort) VALUES (?,?,?)",
               (obj_id, pid, i))


def public_url(kind, row):
    try:
        if kind == "works":
            ed = q("SELECT year FROM editions WHERE id=?", (row["edition_id"],), one=True)
            return url_for("public.work", year=ed["year"], slug=row["slug"])
        if kind == "events":
            ed = q("SELECT year FROM editions WHERE id=?", (row["edition_id"],), one=True)
            return url_for("public.event", year=ed["year"], slug=row["slug"])
        if kind == "pages":
            if row["edition_id"]:
                ed = q("SELECT year FROM editions WHERE id=?", (row["edition_id"],), one=True)
                return url_for("public.edition_page", year=ed["year"], slug=row["slug"])
            return url_for("public.site_page", slug=row["slug"])
        if kind == "people":
            return url_for("public.person", slug=row["slug"])
    except Exception:
        return None


# --------------------------------------------------------------- dashboard

@bp.route("/")
def dashboard():
    ed = g.ed
    stats = {}
    if ed:
        for t in ("works", "events"):
            stats[t] = q(f"SELECT COUNT(*) c FROM {t} WHERE edition_id=?", (ed["id"],), one=True)["c"]
        stats["pages"] = q("SELECT COUNT(*) c FROM pages WHERE edition_id=? OR edition_id IS NULL", (ed["id"],), one=True)["c"]
        stats["media"] = q("SELECT COUNT(*) c FROM media WHERE edition_id=?", (ed["id"],), one=True)["c"]
        stats["docs"] = q("SELECT COUNT(*) c FROM media WHERE edition_id=? AND phase='documentation'", (ed["id"],), one=True)["c"]
        stats["partners"] = len(partners_for(ed["id"]))
    stats["people"] = q("SELECT COUNT(*) c FROM people", one=True)["c"]
    missing = []
    if ed:
        missing = q("""SELECT 'works' t, id, title FROM works WHERE edition_id=:e AND (description_md='' OR cover_media_id IS NULL)
                       UNION ALL
                       SELECT 'events', id, title FROM events WHERE edition_id=:e AND description_md=''""", {"e": ed["id"]})
    activity = q("""SELECT a.*, u.name, u.email FROM activity a LEFT JOIN users u ON u.id=a.user_id
                    ORDER BY a.id DESC LIMIT 15""")
    recent = q("SELECT * FROM media ORDER BY id DESC LIMIT 12")
    return render_template("admin/dashboard.html", stats=stats, missing=missing, activity=activity, recent=recent)


@bp.route("/switch/<int:eid>", methods=["POST"])
def switch_edition(eid):
    if q("SELECT id FROM editions WHERE id=?", (eid,), one=True):
        session["ed_id"] = eid
    return redirect(request.form.get("next") or url_for("admin.dashboard"))


@bp.route("/preview", methods=["POST"])
def preview():
    """Markdown -> HTML for the visual editor."""
    return jsonify(html=str(editor_html(request.form.get("text", ""), request.form.get("mode", "full"))))


@bp.route("/media/pick", methods=["GET", "POST"])
def media_pick():
    """JSON for the media picker of the visual editor and the partner logos. POST uploads a file first."""
    new = None
    if request.method == "POST":
        f = request.files.get("file")
        if not f or not f.filename:
            abort(400, "No file chosen.")
        new = save_upload(f, g.ed["id"] if g.ed else None, public=True)
        log("uploaded media", f.filename)
    items = [{"id": m["id"], "kind": m["kind"], "title": m["title"] or m["original_name"] or m["external_url"],
              "thumb": media_url(m, 400) if m["kind"] == "image" else "", "public": m["public"]}
             for m in edition_media_choices()]
    return jsonify(items=items, new=new)


# ------------------------------------------------------------ generic CRUD

@bp.route("/<kind>/")
def entity_list(kind):
    cfg = ENTITIES.get(kind) or abort(404)
    if cfg["scoped"] and not g.ed:
        flash("Create an edition first.")
        return redirect(url_for("admin.editions"))
    if kind == "pages":
        rows = q(f"SELECT * FROM pages WHERE edition_id=? ORDER BY {cfg['order']}", (g.ed["id"],))
        site_rows = q(f"SELECT * FROM pages WHERE edition_id IS NULL ORDER BY {cfg['order']}")
    elif cfg["scoped"]:
        rows, site_rows = q(f"SELECT * FROM {cfg['table']} WHERE edition_id=? ORDER BY {cfg['order']}", (g.ed["id"],)), None
    else:
        rows, site_rows = q(f"SELECT * FROM {cfg['table']} ORDER BY {cfg['order']}"), None
    items = []
    for r in rows:
        d = dict(r)
        if cfg.get("people_table"):
            d["_people"] = ", ".join(p["name"] for p in people_for(cfg["people_table"], cfg["people_key"], r["id"]))
        if kind == "people":
            d["_years"] = [x["year"] for x in q(
                """SELECT DISTINCT ed.year FROM editions ed WHERE ed.id IN (
                     SELECT w.edition_id FROM works w JOIN work_people wp ON wp.work_id=w.id WHERE wp.person_id=:p
                     UNION SELECT e.edition_id FROM events e JOIN event_people ep ON ep.event_id=e.id WHERE ep.person_id=:p
                     UNION SELECT edition_id FROM edition_people WHERE person_id=:p) ORDER BY ed.year DESC""",
                {"p": r["id"]})]
        items.append(d)
    return render_template("admin/list.html", kind=kind, cfg=cfg, items=items, site_rows=site_rows)


@bp.route("/<kind>/new", methods=["GET", "POST"])
@bp.route("/<kind>/<int:oid>", methods=["GET", "POST"])
def entity_edit(kind, oid=None):
    cfg = ENTITIES.get(kind) or abort(404)
    table = cfg["table"]
    row = q(f"SELECT * FROM {table} WHERE id=?", (oid,), one=True) if oid else None
    if oid and not row:
        abort(404)
    if cfg["scoped"] and not g.ed and not row:
        return redirect(url_for("admin.editions"))

    if request.method == "POST":
        data = {}
        for name, _label, ftype, _h in cfg["fields"]:
            if name.startswith("_"):
                continue
            data[name] = form_value("text" if ftype == "private" else ftype.split(":")[0], name) \
                if ftype != "private" else request.form.get(name, "").replace("\r\n", "\n")
        title_field = "name" if kind == "people" else "title"
        if not data.get(title_field):
            flash("Title / name is required.")
            return render_template("admin/edit.html", kind=kind, cfg=cfg, row=dict(row or {}, **data),
                                   people=all_people(), selected=[], media=[], choices=[], pub=None)
        if kind == "people" and not data.get("sort_name"):
            data["sort_name"] = data["name"].split()[-1] + " " + data["name"]

        # scope
        if kind == "pages":
            edition_id = None if request.form.get("_scope") == "site" else (
                row["edition_id"] if row and row["edition_id"] else g.ed["id"])
            scope_sql, scope_args = ("AND IFNULL(edition_id,0)=?", (edition_id or 0,))
        elif cfg["scoped"]:
            edition_id = row["edition_id"] if row else g.ed["id"]
            scope_sql, scope_args = ("AND edition_id=?", (edition_id,))
        else:
            edition_id, scope_sql, scope_args = None, "", ()
        data["slug"] = unique_slug(table, slugify(data.get("slug") or data[title_field]), scope_sql, scope_args,
                                   exclude_id=oid)
        if kind == "pages" or cfg["scoped"]:
            data["edition_id"] = edition_id

        if row:
            sets = ", ".join(f"{k}=?" for k in data)
            ex(f"UPDATE {table} SET {sets}, updated_at=datetime('now') WHERE id=?", (*data.values(), oid))
        else:
            cols = ", ".join(data)
            oid = ex(f"INSERT INTO {table} ({cols}) VALUES ({','.join('?' * len(data))})", tuple(data.values()))
        if cfg.get("people_table"):
            save_people(cfg, oid)
        log(f"saved {cfg['singular']}", data[title_field])
        flash("Saved.")
        return redirect(url_for("admin.entity_edit", kind=kind, oid=oid))

    selected = []
    if row and cfg.get("people_table"):
        selected = [p["id"] for p in people_for(cfg["people_table"], cfg["people_key"], oid)]
    media = linked_media(cfg["target"], oid) if row else []
    linked_ids = {m["id"] for m in media}
    choices = [m for m in edition_media_choices() if m["id"] not in linked_ids] if row else []
    extra = {}
    if kind == "people" and row:
        extra["history"] = q(
            """SELECT 'work' t, w.title, ed.year, w.id FROM works w JOIN work_people x ON x.work_id=w.id
                 JOIN editions ed ON ed.id=w.edition_id WHERE x.person_id=:p
               UNION ALL SELECT 'event', e.title, ed.year, e.id FROM events e JOIN event_people x ON x.event_id=e.id
                 JOIN editions ed ON ed.id=e.edition_id WHERE x.person_id=:p
               UNION ALL SELECT 'team: ' || x.role, '', ed.year, ed.id FROM edition_people x
                 JOIN editions ed ON ed.id=x.edition_id WHERE x.person_id=:p ORDER BY 3 DESC""", {"p": oid})
    return render_template("admin/edit.html", kind=kind, cfg=cfg, row=row, people=all_people(), selected=selected,
                           media=media, choices=choices, pub=public_url(kind, row) if row else None, **extra)


@bp.route("/<kind>/<int:oid>/delete", methods=["POST"])
def entity_delete(kind, oid):
    cfg = ENTITIES.get(kind) or abort(404)
    row = q(f"SELECT * FROM {cfg['table']} WHERE id=?", (oid,), one=True) or abort(404)
    ex("DELETE FROM media_links WHERE target_type=? AND target_id=?", (cfg["target"], oid))
    ex(f"DELETE FROM {cfg['table']} WHERE id=?", (oid,))
    log(f"deleted {cfg['singular']}", row["name"] if kind == "people" else row["title"])
    flash("Deleted. Attached media files were kept in the library.")
    return redirect(url_for("admin.entity_list", kind=kind))


# ------------------------------------------------------- media on records

TARGET_TABLE = {"work": "works", "event": "events", "page": "pages", "person": "people", "edition": "editions"}
TARGET_KIND = {"work": "works", "event": "events", "page": "pages", "person": "people"}


def back_to(target_type, target_id):
    if target_type == "edition":
        return url_for("admin.edition_edit", eid=target_id) + "#media"
    return url_for("admin.entity_edit", kind=TARGET_KIND[target_type], oid=target_id) + "#media"


@bp.route("/attach/<target_type>/<int:target_id>", methods=["POST"])
def attach(target_type, target_id):
    if target_type not in TARGET_TABLE:
        abort(404)
    target = q(f"SELECT * FROM {TARGET_TABLE[target_type]} WHERE id=?", (target_id,), one=True) or abort(404)
    ed_id = target["edition_id"] if "edition_id" in target.keys() else (target_id if target_type == "edition" else (g.ed["id"] if g.ed else None))
    phase = request.form.get("phase", "asset")
    public = bool(request.form.get("public"))
    n = 0
    for f in request.files.getlist("files"):
        if f and f.filename:
            mid = save_upload(f, ed_id, phase=phase, public=public, credit=request.form.get("credit", ""))
            link_media(mid, target_type, target_id)
            n += 1
    url = request.form.get("url", "").strip()
    if url:
        mid = ex("""INSERT INTO media (edition_id, kind, external_url, title, phase, public, uploaded_by)
                    VALUES (?,?,?,?,?,?,?)""",
                 (ed_id, "link", url, request.form.get("url_title", "") or url, phase, 1 if public else 0, g.user["id"]))
        link_media(mid, target_type, target_id)
        n += 1
    for mid in request.form.getlist("existing"):
        if mid.isdigit():
            link_media(int(mid), target_type, target_id)
            n += 1
    if n:
        log("attached media", f"{n} → {target_type} #{target_id}")
        flash(f"{n} item(s) attached.")
    return redirect(back_to(target_type, target_id))


@bp.route("/link/<target_type>/<int:target_id>/<int:mid>/<action>", methods=["POST"])
def link_action(target_type, target_id, mid, action):
    if target_type not in TARGET_TABLE:
        abort(404)
    if action == "unlink":
        ex("DELETE FROM media_links WHERE media_id=? AND target_type=? AND target_id=?", (mid, target_type, target_id))
    elif action in ("up", "down"):
        rows = [r["media_id"] for r in q("SELECT media_id FROM media_links WHERE target_type=? AND target_id=? ORDER BY sort, id",
                                         (target_type, target_id))]
        if mid in rows:
            i = rows.index(mid)
            j = i - 1 if action == "up" else i + 1
            if 0 <= j < len(rows):
                rows[i], rows[j] = rows[j], rows[i]
            for k, m in enumerate(rows):
                ex("UPDATE media_links SET sort=? WHERE media_id=? AND target_type=? AND target_id=?", (k, m, target_type, target_id))
    elif action == "cover":
        col = {"work": "cover_media_id", "event": "cover_media_id", "person": "photo_media_id",
               "edition": "hero_media_id"}.get(target_type)
        if col:
            ex(f"UPDATE {TARGET_TABLE[target_type]} SET {col}=? WHERE id=?", (mid, target_id))
    elif action == "plan" and target_type == "edition":
        ex("UPDATE editions SET plan_media_id=? WHERE id=?", (mid, target_id))
    nxt = request.form.get("next", "")
    return redirect(nxt if nxt.startswith("/admin/") else back_to(target_type, target_id))


# ------------------------------------------------------------ media library

@bp.route("/media/")
def media_library():
    kind = request.args.get("kind", "")
    phase = request.args.get("phase", "")
    scope = request.args.get("scope", "edition")
    qtext = request.args.get("q", "").strip()
    sql, args = "SELECT * FROM media WHERE 1=1", []
    if scope == "edition" and g.ed:
        sql += " AND edition_id=?"
        args.append(g.ed["id"])
    if kind:
        sql += " AND kind=?"
        args.append(kind)
    if phase:
        sql += " AND phase=?"
        args.append(phase)
    if qtext:
        sql += " AND (title LIKE ? OR original_name LIKE ? OR caption LIKE ? OR tags LIKE ?)"
        args += [f"%{qtext}%"] * 4
    items = q(sql + " ORDER BY id DESC", args)
    links = {}
    for l in q("SELECT * FROM media_links"):
        links.setdefault(l["media_id"], []).append(l)
    total = sum(m["size"] or 0 for m in items)
    return render_template("admin/media.html", items=items, links=links, kind=kind, phase=phase, scope=scope,
                           qtext=qtext, total=human_size(total))


@bp.route("/media/upload", methods=["POST"])
def media_upload():
    ed_id = g.ed["id"] if g.ed and request.form.get("scope") != "common" else None
    n = 0
    for f in request.files.getlist("files"):
        if f and f.filename:
            save_upload(f, ed_id, phase=request.form.get("phase", "asset"), public=bool(request.form.get("public")),
                        credit=request.form.get("credit", ""), tags=request.form.get("tags", ""))
            n += 1
    url = request.form.get("url", "").strip()
    if url:
        ex("""INSERT INTO media (edition_id, kind, external_url, title, phase, public, uploaded_by) VALUES (?,?,?,?,?,?,?)""",
           (ed_id, "link", url, request.form.get("url_title") or url, request.form.get("phase", "asset"),
            1 if request.form.get("public") else 0, g.user["id"]))
        n += 1
    log("uploaded media", f"{n} file(s)")
    flash(f"{n} item(s) added.")
    return redirect(url_for("admin.media_library", phase=request.form.get("phase", "")))


@bp.route("/media/<int:mid>", methods=["GET", "POST"])
def media_edit(mid):
    m = get_media(mid) or abort(404)
    if request.method == "POST":
        ed = request.form.get("edition_id")
        ex("""UPDATE media SET title=?, caption=?, credit=?, tags=?, phase=?, public=?, edition_id=?, external_url=?
              WHERE id=?""",
           (request.form.get("title", "").strip(), request.form.get("caption", "").strip(),
            request.form.get("credit", "").strip(), request.form.get("tags", "").strip(),
            request.form.get("phase", "asset"), 1 if request.form.get("public") else 0,
            int(ed) if ed and ed.isdigit() else None, request.form.get("external_url", m["external_url"]).strip(), mid))
        tt, tid = request.form.get("link_target", ""), request.form.get("link_id", "")
        if tt in TARGET_TABLE and tid.isdigit():
            link_media(mid, tt, int(tid))
        rep = request.files.get("replace")
        if rep and rep.filename and kind_for(rep.filename) == m["kind"]:
            delete_media_files(m)
            path = os.path.join(current_app.config["UPLOAD_FOLDER"], m["filename"])
            rep.save(path)
            ex("UPDATE media SET size=?, original_name=? WHERE id=?", (os.path.getsize(path), rep.filename, mid))
        log("edited media", m["title"] or m["original_name"])
        flash("Saved.")
        return redirect(url_for("admin.media_edit", mid=mid))
    links = []
    for l in q("SELECT * FROM media_links WHERE media_id=?", (mid,)):
        t = q(f"SELECT * FROM {TARGET_TABLE[l['target_type']]} WHERE id=?", (l["target_id"],), one=True)
        if t:
            label = t["name"] if l["target_type"] == "person" else (t["title"] or str(t["year"]) if l["target_type"] == "edition" else t["title"])
            links.append((l, label))
    targets = {}
    if g.ed:
        targets["work"] = q("SELECT id, title AS label FROM works WHERE edition_id=? ORDER BY sort", (g.ed["id"],))
        targets["event"] = q("SELECT id, date || ' ' || start_time || ' ' || title AS label FROM events WHERE edition_id=? ORDER BY date, start_time", (g.ed["id"],))
        targets["page"] = q("SELECT id, title AS label FROM pages WHERE edition_id=? OR edition_id IS NULL", (g.ed["id"],))
    targets["person"] = q("SELECT id, name AS label FROM people ORDER BY sort_name")
    targets["edition"] = q("SELECT id, year || ' ' || title AS label FROM editions ORDER BY year DESC")
    return render_template("admin/media_edit.html", m=m, links=links, targets=targets)


@bp.route("/media/<int:mid>/delete", methods=["POST"])
def media_delete(mid):
    m = get_media(mid) or abort(404)
    delete_media_files(m)
    ex("DELETE FROM media WHERE id=?", (mid,))
    log("deleted media", m["title"] or m["original_name"])
    flash("File deleted.")
    return redirect(url_for("admin.media_library"))


# ------------------------------------------------------------------ editions

EDITION_FIELDS = ["year", "numeral", "title", "subtitle", "theme", "start_date", "end_date", "dates_label",
                  "venue", "city", "accent", "intro_md", "curatorial_md", "documentation_md", "credits_md"]


@bp.route("/editions/")
def editions():
    rows = []
    for e in q("SELECT * FROM editions ORDER BY year DESC"):
        c = q("""SELECT (SELECT COUNT(*) FROM works WHERE edition_id=:i) w, (SELECT COUNT(*) FROM events WHERE edition_id=:i) ev,
                        (SELECT COUNT(*) FROM media WHERE edition_id=:i) m""", {"i": e["id"]}, one=True)
        rows.append((e, c))
    return render_template("admin/editions.html", rows=rows)


@bp.route("/editions/new", methods=["GET", "POST"])
@admin_required
def edition_new():
    if request.method == "POST":
        try:
            year = int(request.form.get("year", ""))
        except ValueError:
            flash("Year is required.")
            return redirect(url_for("admin.edition_new"))
        if q("SELECT id FROM editions WHERE year=?", (year,), one=True):
            flash(f"An edition for {year} already exists.")
            return redirect(url_for("admin.edition_new"))
        src = q("SELECT * FROM editions WHERE id=?", (request.form.get("copy_from") or 0,), one=True)
        eid = ex("""INSERT INTO editions (year, numeral, title, theme, venue, city, accent, credits_md, status)
                    VALUES (?,?,?,?,?,?,?,?, 'draft')""",
                 (year, request.form.get("numeral", ""), request.form.get("title", "") or (src["title"] if src else "Stereoscopus"),
                  request.form.get("theme", ""), src["venue"] if src else "", src["city"] if src else "",
                  src["accent"] if src else "#9a5b13", src["credits_md"] if src and request.form.get("copy_credits") else ""))
        if src and request.form.get("copy_credits"):
            for p in partners_for(src["id"]):
                ex("INSERT INTO partners (edition_id, role, name, url, logo_media_id, sort) VALUES (?,?,?,?,?,?)",
                   (eid, p["role"], p["name"], p["url"], p["logo_media_id"], p["sort"]))
        if src and request.form.get("copy_pages"):
            for p in q("SELECT * FROM pages WHERE edition_id=?", (src["id"],)):
                ex("INSERT INTO pages (edition_id, slug, title, body_md, in_nav, sort, published) VALUES (?,?,?,?,?,?,0)",
                   (eid, p["slug"], p["title"], p["body_md"], p["in_nav"], p["sort"]))
        if src and request.form.get("copy_team"):
            for t in q("SELECT * FROM edition_people WHERE edition_id=?", (src["id"],)):
                ex("INSERT INTO edition_people (edition_id, person_id, role, sort) VALUES (?,?,?,?)",
                   (eid, t["person_id"], t["role"], t["sort"]))
        session["ed_id"] = eid
        log("created edition", str(year))
        flash(f"Edition {year} created as a draft. It is only visible to logged-in users until you make it current.")
        return redirect(url_for("admin.edition_edit", eid=eid))
    last = q("SELECT * FROM editions ORDER BY year DESC LIMIT 1", one=True)
    return render_template("admin/edition_new.html", last=last, next_year=(last["year"] + 1) if last else datetime.now().year)


@bp.route("/editions/<int:eid>", methods=["GET", "POST"])
def edition_edit(eid):
    ed = q("SELECT * FROM editions WHERE id=?", (eid,), one=True) or abort(404)
    if request.method == "POST":
        data = {k: request.form.get(k, "").replace("\r\n", "\n") for k in EDITION_FIELDS}
        try:
            data["year"] = int(data["year"])
        except ValueError:
            data["year"] = ed["year"]
        clash = q("SELECT id FROM editions WHERE year=? AND id!=?", (data["year"], eid), one=True)
        if clash:
            data["year"] = ed["year"]
            flash("Another edition already uses that year.")
        data["start_date"] = data["start_date"] or None
        data["end_date"] = data["end_date"] or None
        sets = ", ".join(f"{k}=?" for k in data)
        ex(f"UPDATE editions SET {sets}, updated_at=datetime('now') WHERE id=?", (*data.values(), eid))
        # team
        ex("DELETE FROM edition_people WHERE edition_id=?", (eid,))
        for i, (pid, role) in enumerate(zip(request.form.getlist("team_person"), request.form.getlist("team_role"))):
            if pid.isdigit():
                ex("INSERT INTO edition_people (edition_id, person_id, role, sort) VALUES (?,?,?,?)", (eid, int(pid), role.strip(), i))
        # partners and funders
        if request.form.get("partners_form"):
            ex("DELETE FROM partners WHERE edition_id=?", (eid,))
            rows = zip(*(request.form.getlist("partner_" + k) for k in ("role", "name", "url", "logo")))
            for i, (role, name, url, logo) in enumerate(rows):
                logo = int(logo) if logo.isdigit() and get_media(int(logo)) else None
                if name.strip() or logo:
                    if url.strip() and not clean_url(url):
                        flash(f"The website of {name.strip() or 'a partner'} is not a valid address and was not saved.")
                    ex("INSERT INTO partners (edition_id, role, name, url, logo_media_id, sort) VALUES (?,?,?,?,?,?)",
                       (eid, "funder" if role == "funder" else "partner", name.strip(), clean_url(url), logo, i))
        log("saved edition", str(data["year"]))
        flash("Saved.")
        return redirect(url_for("admin.edition_edit", eid=eid))
    team = q("SELECT ep.*, p.name FROM edition_people ep JOIN people p ON p.id=ep.person_id WHERE edition_id=? ORDER BY sort", (eid,))
    media = linked_media("edition", eid)
    linked_ids = {m["id"] for m in media}
    choices = [m for m in q("SELECT * FROM media WHERE edition_id=? OR edition_id IS NULL ORDER BY id DESC", (eid,)) if m["id"] not in linked_ids]
    return render_template("admin/edition_edit.html", e=ed, team=team, partners=partners_for(eid), people=all_people(), media=media, choices=choices)


@bp.route("/editions/<int:eid>/status", methods=["POST"])
@admin_required
def edition_status(eid):
    status = request.form.get("status")
    if status not in ("draft", "current", "archived"):
        abort(400)
    if status == "current":
        ex("UPDATE editions SET status='archived' WHERE status='current'")
    ex("UPDATE editions SET status=? WHERE id=?", (status, eid))
    log("edition status", f"#{eid} → {status}")
    flash(f"Edition is now {status}." + (" The previous current edition was moved to the archive." if status == "current" else ""))
    return redirect(url_for("admin.editions"))


@bp.route("/editions/<int:eid>/delete", methods=["POST"])
@admin_required
def edition_delete(eid):
    ed = q("SELECT * FROM editions WHERE id=?", (eid,), one=True) or abort(404)
    if request.form.get("confirm") != str(ed["year"]):
        flash("Type the year to confirm deletion.")
        return redirect(url_for("admin.edition_edit", eid=eid))
    for m in q("SELECT * FROM media WHERE edition_id=?", (eid,)):
        delete_media_files(m)
        ex("DELETE FROM media WHERE id=?", (m["id"],))
    for t, tt in (("works", "work"), ("events", "event"), ("pages", "page")):
        ex(f"DELETE FROM media_links WHERE target_type=? AND target_id IN (SELECT id FROM {t} WHERE edition_id=?)", (tt, eid))
    ex("DELETE FROM media_links WHERE target_type='edition' AND target_id=?", (eid,))
    ex("DELETE FROM editions WHERE id=?", (eid,))
    session.pop("ed_id", None)
    log("deleted edition", str(ed["year"]))
    flash(f"Edition {ed['year']} deleted.")
    return redirect(url_for("admin.editions"))


# --------------------------------------------------------------------- users

@bp.route("/users/")
@admin_required
def users():
    return render_template("admin/users.html", users=q("SELECT * FROM users ORDER BY role, email"))


@bp.route("/users/new", methods=["GET", "POST"])
@bp.route("/users/<int:uid>", methods=["GET", "POST"])
@admin_required
def user_edit(uid=None):
    u = q("SELECT * FROM users WHERE id=?", (uid,), one=True) if uid else None
    if uid and not u:
        abort(404)
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        name = request.form.get("name", "").strip()
        role = request.form.get("role") if request.form.get("role") in ("admin", "editor") else "editor"
        active = 1 if request.form.get("active") else 0
        pw = request.form.get("password", "")
        if not email or "@" not in email:
            flash("A valid email is required.")
            return redirect(request.url)
        other = q("SELECT id FROM users WHERE email=? AND id!=?", (email, uid or 0), one=True)
        if other:
            flash("That email is already in use.")
            return redirect(request.url)
        if u and u["id"] == g.user["id"] and (role != "admin" or not active):
            flash("You cannot remove your own admin rights or deactivate yourself.")
            return redirect(request.url)
        if pw and len(pw) < 8:
            flash("Passwords must be at least 8 characters.")
            return redirect(request.url)
        if u:
            ex("UPDATE users SET email=?, name=?, role=?, active=? WHERE id=?", (email, name, role, active, uid))
            if pw:
                ex("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(pw), uid))
        else:
            if not pw:
                flash("Set an initial password.")
                return redirect(request.url)
            uid = ex("INSERT INTO users (email, name, role, active, password_hash) VALUES (?,?,?,?,?)",
                     (email, name, role, active, generate_password_hash(pw)))
        log("saved user", email)
        flash("User saved." + (" Send them the password through a safe channel." if pw else ""))
        return redirect(url_for("admin.users"))
    return render_template("admin/user_edit.html", u=u)


@bp.route("/users/<int:uid>/delete", methods=["POST"])
@admin_required
def user_delete(uid):
    if uid == g.user["id"]:
        flash("You cannot delete your own account.")
    else:
        ex("DELETE FROM users WHERE id=?", (uid,))
        log("deleted user", f"#{uid}")
        flash("User deleted.")
    return redirect(url_for("admin.users"))


@bp.route("/account", methods=["GET", "POST"])
def account():
    if request.method == "POST":
        from werkzeug.security import check_password_hash
        ex("UPDATE users SET name=? WHERE id=?", (request.form.get("name", "").strip(), g.user["id"]))
        new = request.form.get("new_password", "")
        if new:
            if not check_password_hash(g.user["password_hash"], request.form.get("current_password", "")):
                flash("Current password is wrong.")
                return redirect(url_for("admin.account"))
            if len(new) < 8:
                flash("Passwords must be at least 8 characters.")
                return redirect(url_for("admin.account"))
            ex("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new), g.user["id"]))
            flash("Password changed.")
        else:
            flash("Saved.")
        return redirect(url_for("admin.account"))
    return render_template("admin/account.html")


# ------------------------------------------------------------------ settings

SETTINGS = [
    ("site_name", "Festival name", "text"), ("site_tagline", "Tagline", "text"),
    ("organiser", "Organiser line", "text"), ("contact_email", "Public contact email", "text"),
    ("footer_md", "Footer text", "md"),
]


@bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        for k, _l, _t in SETTINGS:
            ex("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (k, request.form.get(k, "").replace("\r\n", "\n")))
        log("saved settings")
        flash("Saved.")
        return redirect(url_for("admin.settings"))
    vals = {r["key"]: r["value"] for r in q("SELECT * FROM settings")}
    return render_template("admin/settings.html", fields=SETTINGS, vals=vals)


@bp.route("/backup")
@admin_required
def backup():
    """Download the full site (database + uploads) as a zip."""
    cfg = current_app.config
    tmpdir = tempfile.mkdtemp()
    snap = os.path.join(tmpdir, "stereoscopus.sqlite3")
    src = sqlite3.connect(cfg["DATABASE"])
    dst = sqlite3.connect(snap)
    src.backup(dst)
    src.close()
    dst.close()
    out = os.path.join(tmpdir, "backup.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.write(snap, "stereoscopus.sqlite3")
        for root, _dirs, files in os.walk(cfg["UPLOAD_FOLDER"]):
            if "_cache" in root:
                continue
            for f in files:
                full = os.path.join(root, f)
                z.write(full, os.path.join("uploads", os.path.relpath(full, cfg["UPLOAD_FOLDER"])))
    log("downloaded backup")
    name = f"stereoscopus-backup-{datetime.now():%Y%m%d-%H%M}.zip"
    resp = send_file(out, as_attachment=True, download_name=name)
    resp.call_on_close(lambda: shutil.rmtree(tmpdir, ignore_errors=True))
    return resp
