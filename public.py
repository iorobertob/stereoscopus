"""Public website + login."""
import os
from collections import OrderedDict

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.security import check_password_hash

from core import (can_see_media, current_edition, ex, get_media, linked_media, partners_for, people_for, q,
                  is_svg, thumb_path, visible_edition, THUMB_WIDTHS)

bp = Blueprint("public", __name__)

KIND_LABELS = {
    "opening": "opening", "talk": "talk", "listening": "listening session", "walk": "walkshop",
    "concert": "concert", "performance": "performance", "workshop": "workshop", "screening": "screening",
    "other": "event",
}


def _pub():
    """SQL fragment: hide unpublished items from anonymous visitors."""
    return "" if g.user else " AND published=1"


def edition_works(ed):
    works = q(f"SELECT * FROM works WHERE edition_id=? {_pub()} ORDER BY sort, room, title", (ed["id"],))
    return [dict(w, people=people_for("work_people", "work_id", w["id"])) for w in works]


def edition_events(ed):
    evs = q(f"SELECT * FROM events WHERE edition_id=? {_pub()} ORDER BY date, start_time, sort", (ed["id"],))
    return [dict(e, people=people_for("event_people", "event_id", e["id"])) for e in evs]


def by_day(events):
    days = OrderedDict()
    for e in events:
        days.setdefault(e["date"] or "", []).append(e)
    return days


def edition_nav(ed):
    return q(f"SELECT slug, title FROM pages WHERE edition_id=? AND in_nav=1 {_pub()} ORDER BY sort", (ed["id"],))


def participants(ed):
    rows = q(
        f"""SELECT p.*, 'work' AS src, w.title AS item_title, w.slug AS item_slug, w.room AS item_meta
              FROM people p JOIN work_people wp ON wp.person_id=p.id JOIN works w ON w.id=wp.work_id
              WHERE w.edition_id=? {_pub().replace('published', 'w.published')}
            UNION ALL
            SELECT p.*, 'event' AS src, e.title AS item_title, e.slug AS item_slug, e.kind AS item_meta
              FROM people p JOIN event_people ep ON ep.person_id=p.id JOIN events e ON e.id=ep.event_id
              WHERE e.edition_id=? {_pub().replace('published', 'e.published')}""",
        (ed["id"], ed["id"]),
    )
    people = OrderedDict()
    for r in rows:
        d = people.setdefault(r["id"], dict(r, items=[]))
        d["items"].append({"src": r["src"], "title": r["item_title"], "slug": r["item_slug"], "meta": r["item_meta"]})
    return sorted(people.values(), key=lambda p: (p["sort_name"] or p["name"]).lower())


def has_documentation(ed):
    """The menu shows "documentation" once there is something to see (always when logged in)."""
    return bool(g.user or ed["documentation_md"] or q(
        "SELECT 1 FROM media WHERE edition_id=? AND phase='documentation' AND public=1 LIMIT 1", (ed["id"],), one=True))


def render_edition(tpl, ed, **kw):
    return render_template(tpl, ed=ed, ed_nav=edition_nav(ed), kind_labels=KIND_LABELS,
                           has_docs=has_documentation(ed), **kw)


# ------------------------------------------------------------------ routes

@bp.route("/")
def index():
    ed = current_edition()
    if not ed:
        if g.user:
            return redirect(url_for("admin.dashboard"))
        return render_template("error.html", code="", msg="The festival website is being prepared.")
    return edition_home(ed["year"])


@bp.route("/<int:year>/")
def edition_home(year):
    ed = visible_edition(year)
    works = edition_works(ed)
    events = edition_events(ed)
    parts = participants(ed)
    doc_count = q("SELECT COUNT(*) c FROM media WHERE edition_id=? AND phase='documentation' AND public=1",
                  (ed["id"],), one=True)["c"]
    stats = {
        "works": len(works),
        "talks": sum(1 for e in events if e["kind"] in ("talk", "listening", "walk", "workshop")),
        "concerts": sum(1 for e in events if e["kind"] in ("concert", "performance")),
        "participants": len(parts),
    }
    return render_edition("public/edition.html", ed, works=works, days=by_day(events), stats=stats,
                          doc_count=doc_count,
                          partners=partners_for(ed["id"]))


@bp.route("/<int:year>/program")
def program(year):
    ed = visible_edition(year)
    return render_edition("public/program.html", ed, days=by_day(edition_events(ed)))


@bp.route("/<int:year>/program/<slug>")
def event(year, slug):
    ed = visible_edition(year)
    e = q(f"SELECT * FROM events WHERE edition_id=? AND slug=? {_pub()}", (ed["id"], slug), one=True) or abort(404)
    media = linked_media("event", e["id"], public_only=not g.user)
    return render_edition("public/item.html", ed, item=e, item_type="event",
                          people=people_for("event_people", "event_id", e["id"]),
                          assets=[m for m in media if m["phase"] == "asset"],
                          docs=[m for m in media if m["phase"] == "documentation"])


@bp.route("/<int:year>/exhibition")
def exhibition(year):
    ed = visible_edition(year)
    plan = get_media(ed["plan_media_id"])
    if plan and not can_see_media(plan):
        plan = None
    return render_edition("public/exhibition.html", ed, works=edition_works(ed), plan=plan)


@bp.route("/<int:year>/works/<slug>")
def work(year, slug):
    ed = visible_edition(year)
    w = q(f"SELECT * FROM works WHERE edition_id=? AND slug=? {_pub()}", (ed["id"], slug), one=True) or abort(404)
    media = linked_media("work", w["id"], public_only=not g.user)
    related = q(
        f"""SELECT DISTINCT e.* FROM events e JOIN event_people ep ON ep.event_id=e.id
            WHERE e.edition_id=? AND ep.person_id IN (SELECT person_id FROM work_people WHERE work_id=?)
            {_pub().replace('published', 'e.published')} ORDER BY e.date, e.start_time""",
        (ed["id"], w["id"]))
    return render_edition("public/item.html", ed, item=w, item_type="work",
                          people=people_for("work_people", "work_id", w["id"]), related=related,
                          assets=[m for m in media if m["phase"] == "asset"],
                          docs=[m for m in media if m["phase"] == "documentation"])


@bp.route("/<int:year>/participants")
def participants_page(year):
    ed = visible_edition(year)
    team = q("""SELECT p.*, ep.role FROM edition_people ep JOIN people p ON p.id=ep.person_id
                WHERE ep.edition_id=? ORDER BY ep.sort, p.name""", (ed["id"],))
    return render_edition("public/participants.html", ed, people=participants(ed), team=team)


@bp.route("/<int:year>/documentation")
def documentation(year):
    ed = visible_edition(year)
    pub = "" if g.user else " AND m.public=1"
    media = q(f"""SELECT m.* FROM media m WHERE m.edition_id=? AND m.phase='documentation' {pub}
                  ORDER BY m.created_at, m.id""", (ed["id"],))
    # group by what each file documents
    groups = OrderedDict()
    links = {}
    for l in q("""SELECT l.*, COALESCE(w.title, e.title) AS t, COALESCE(w.slug, e.slug) AS s
                  FROM media_links l LEFT JOIN works w ON l.target_type='work' AND w.id=l.target_id
                  LEFT JOIN events e ON l.target_type='event' AND e.id=l.target_id
                  WHERE l.target_type IN ('work','event')"""):
        links.setdefault(l["media_id"], (l["target_type"], l["t"], l["s"]))
    for m in media:
        key = links.get(m["id"], ("edition", "", ""))
        groups.setdefault(key, []).append(m)
    ordered = sorted(groups.items(), key=lambda kv: (kv[0][0] != "edition", kv[0][0], kv[0][1] or ""))
    return render_edition("public/documentation.html", ed, groups=ordered, total=len(media))


@bp.route("/<int:year>/p/<slug>")
def edition_page(year, slug):
    ed = visible_edition(year)
    p = q(f"SELECT * FROM pages WHERE edition_id=? AND slug=? {_pub()}", (ed["id"], slug), one=True) or abort(404)
    return render_edition("public/page.html", ed, page=p,
                          media=linked_media("page", p["id"], public_only=not g.user))


@bp.route("/p/<slug>")
def site_page(slug):
    p = q(f"SELECT * FROM pages WHERE edition_id IS NULL AND slug=? {_pub()}", (slug,), one=True) or abort(404)
    return render_template("public/page.html", ed=current_edition(), ed_nav=[], page=p,
                           media=linked_media("page", p["id"], public_only=not g.user), site_level=True)


@bp.route("/people/<slug>")
def person(slug):
    p = q("SELECT * FROM people WHERE slug=?", (slug,), one=True) or abort(404)
    hide_draft = "" if g.user else " AND ed.status!='draft'"
    pubw = "" if g.user else " AND w.published=1"
    pube = "" if g.user else " AND e.published=1"
    works = q(f"""SELECT w.*, ed.year AS ed_year FROM works w JOIN work_people wp ON wp.work_id=w.id
                  JOIN editions ed ON ed.id=w.edition_id WHERE wp.person_id=? {hide_draft}{pubw}
                  ORDER BY ed_year DESC, w.sort""", (p["id"],))
    events = q(f"""SELECT e.*, ed.year AS ed_year FROM events e JOIN event_people ep ON ep.event_id=e.id
                   JOIN editions ed ON ed.id=e.edition_id WHERE ep.person_id=? {hide_draft}{pube}
                   ORDER BY ed_year DESC, e.date, e.start_time""", (p["id"],))
    roles = q(f"""SELECT x.role, ed.year FROM edition_people x JOIN editions ed ON ed.id=x.edition_id
                  WHERE x.person_id=? {hide_draft} ORDER BY ed.year DESC""", (p["id"],))
    if not (works or events or roles or g.user):
        abort(404)
    years = sorted({r["ed_year"] for r in list(works) + list(events)} | {r["year"] for r in roles}, reverse=True)
    photo = get_media(p["photo_media_id"])
    return render_template("public/person.html", ed=current_edition(), ed_nav=[], person=p, works=works,
                           events=events, roles=roles, years=years, photo=photo,
                           media=[m for m in linked_media("person", p["id"], public_only=not g.user)
                                  if not photo or m["id"] != photo["id"]],
                           kind_labels=KIND_LABELS, site_level=True)


@bp.route("/archive")
def archive():
    hide = "" if g.user else " WHERE status!='draft'"
    eds = q(f"SELECT * FROM editions{hide} ORDER BY year DESC")
    rows = []
    for e in eds:
        c = q("""SELECT (SELECT COUNT(*) FROM works WHERE edition_id=:i AND published=1) w,
                        (SELECT COUNT(*) FROM events WHERE edition_id=:i AND published=1) ev,
                        (SELECT COUNT(*) FROM media WHERE edition_id=:i AND phase='documentation' AND public=1) d""",
              {"i": e["id"]}, one=True)
        rows.append((e, c))
    return render_template("public/archive.html", ed=current_edition(), ed_nav=[], rows=rows, site_level=True)


@bp.route("/favicon.ico")
def favicon():
    return current_app.send_static_file("icons/favicon.ico")


@bp.route("/media/<int:mid>")
def media_file(mid):
    m = get_media(mid) or abort(404)
    if not can_see_media(m):
        abort(404)
    if m["kind"] == "link":
        return redirect(m["external_url"])
    w = request.args.get("w", type=int)
    if w and m["kind"] == "image" and not is_svg(m["filename"]):
        w = min((x for x in THUMB_WIDTHS if x >= w), default=THUMB_WIDTHS[-1])
        path = thumb_path(m, w)
        return send_file(path, mimetype="image/jpeg", max_age=60 * 60 * 24 * 30)
    path = os.path.join(current_app.config["UPLOAD_FOLDER"], m["filename"])
    if not os.path.exists(path):
        abort(404)
    resp = send_file(path, mimetype=m["mime"], conditional=True, max_age=60 * 60 * 24,
                     as_attachment=request.args.get("dl") == "1", download_name=m["original_name"])
    resp.headers["X-Content-Type-Options"] = "nosniff"
    if is_svg(m["filename"]):  # an SVG can contain scripts: never let them run when it is opened directly
        resp.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                                                   "font-src data:; sandbox")
    return resp


# ------------------------------------------------------------------- auth

@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        pw = request.form.get("password", "")
        u = q("SELECT * FROM users WHERE email=? AND active=1", (email,), one=True)
        if u and check_password_hash(u["password_hash"], pw):
            session.clear()
            session.permanent = True
            session["uid"] = u["id"]
            ex("UPDATE users SET last_login=datetime('now') WHERE id=?", (u["id"],))
            nxt = request.args.get("next") or ""
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("admin.dashboard"))
        flash("Wrong email or password.")
    return render_template("public/login.html", ed=None, ed_nav=[], site_level=True)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("public.index"))
