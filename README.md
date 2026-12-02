# Stereoscopus — festival website & CMS

A small, self-contained Flask site with its own content management. No third-party CMS:
everything lives in one SQLite file plus an `uploads/` folder, inside `instance/`.

## Run it

```bash
cd STEREOSCOPUS_WEBSITE
./run.sh                    # first time: creates a virtualenv and installs Flask, Markdown, Pillow
```

Then open http://127.0.0.1:5000 — the admin is at http://127.0.0.1:5000/admin

Before the first run, copy `.env.example` to `.env` and set `ADMIN_EMAIL` and `ADMIN_PASSWORD`: they create the first
admin account. Change the password later under **my account**.

## What is not in this repository

Content and private data stay out of git: `.env` (settings, first admin), `instance/` (database and uploads) and
`seed.py` + `seed_assets/` (an optional prefill with artists' contacts and files). Without them the site starts empty.
To move an existing site to a server, copy its `instance/` folder there over a safe channel (scp, rsync).

## How content is organised

| Thing | Where | Notes |
|---|---|---|
| **Editions** | admin → all editions | One per year. `draft` (only you see it) → `current` (the homepage) → `archived` (public, in /archive). |
| **Works** | admin → works | Exhibition pieces of the selected edition: room code, artists, description, documentation notes, private technical needs. |
| **Programme** | admin → programme | Talks, concerts, walks, opening… with date, time, participants. |
| **People** | admin → people | Shared across all editions, so a returning artist keeps one profile with their full history. Contact & notes fields are private. |
| **Pages & texts** | admin → pages | Per-edition pages, or festival-wide pages (e.g. *About*) shown in every edition. |
| **Media** | admin → media / documentation | Images (also SVG), video, audio, PDFs, external links (YouTube/Vimeo embed). Each file is an **asset** (promo, plans, proposals) or **documentation** (post-facto photos, recordings) and **public** or **private**. Attach any file to any work, event, person, page or edition. |
| **Users** | admin → users | Admins manage everything incl. users & editions; editors edit content. |

Every text box is a visual editor. **image / media** inserts a file from the library or uploads a new one; click a picture in the text to set its size (XS, S, M, L, full, wide), link it, move it or remove it. XS and S pictures sit side by side, which suits logos.
Texts are stored as Markdown (button **markdown** shows the source); pictures are stored as `[[media:12 s link=https://…]]`.

**Organizers, partners and sponsors**: admin → edition → *organizers, partners and sponsors*. Each has a type (organizer / partner / sponsor), name, website and logo, and appears under the credits with the logo linking to the website.

## Every year

1. **all editions → + new edition** (e.g. 2027, numeral III). Choose “start from 2026” to carry over venue, team, credits and the page structure as unpublished drafts.
2. Fill it in while 2026 stays live. Upload a new key image and set it as **hero image**; pick an accent colour.
3. When ready, **make current**. 2026 moves to the archive automatically and keeps its URLs (`/2026/…`).
4. After the festival, upload photos/recordings as *documentation* on each work/event and write the documentation text.

## Public URLs

`/` current edition · `/2026/` · `/2026/program` · `/2026/exhibition` · `/2026/participants` · `/2026/documentation` · `/2026/works/<slug>` · `/2026/program/<slug>` · `/people/<slug>` · `/archive` · `/p/about`

## Backups & deployment

- **admin → download backup** gives a zip of the database + all original uploads.
- For a server: run with gunicorn (`pip install gunicorn; gunicorn -w 2 -b 127.0.0.1:8000 app:app`) behind nginx with HTTPS, and set `SECURE_COOKIES=1` in `.env`. Set `STEREOSCOPUS_DATA=/path/to/data` there to keep the database and uploads outside the code folder. Upload limit: `MAX_UPLOAD_MB` (default 2048).

## Files

`app.py` (setup, CLI) · `core.py` (database, media, markdown) · `public.py` (website) · `admin.py` (CMS) · `schema.sql` · `.env.example` (settings) · `templates/` · `static/` (CSS, self-hosted IBM Plex Mono, JS — including `sonify.js`, which plays the key image as sound).
