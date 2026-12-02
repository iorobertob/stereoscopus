-- Stereoscopus CMS schema (SQLite)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY,
  email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
  name          TEXT NOT NULL DEFAULT '',
  password_hash TEXT NOT NULL,
  role          TEXT NOT NULL DEFAULT 'editor' CHECK (role IN ('admin','editor')),
  active        INTEGER NOT NULL DEFAULT 1,
  created_at    TEXT NOT NULL DEFAULT (datetime('now')),
  last_login    TEXT
);

-- Site-wide key/value settings (festival name, footer, etc.)
CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT ''
);

-- One row per yearly edition of the festival.
-- status: draft (only visible to logged-in users), current (the homepage), archived (in the archive)
CREATE TABLE IF NOT EXISTS editions (
  id               INTEGER PRIMARY KEY,
  year             INTEGER NOT NULL UNIQUE,
  numeral          TEXT NOT NULL DEFAULT '',
  title            TEXT NOT NULL DEFAULT '',
  subtitle         TEXT NOT NULL DEFAULT '',
  theme            TEXT NOT NULL DEFAULT '',
  start_date       TEXT,
  end_date         TEXT,
  dates_label      TEXT NOT NULL DEFAULT '',
  venue            TEXT NOT NULL DEFAULT '',
  city             TEXT NOT NULL DEFAULT '',
  accent           TEXT NOT NULL DEFAULT '#9a5b13',
  intro_md         TEXT NOT NULL DEFAULT '',
  curatorial_md    TEXT NOT NULL DEFAULT '',
  documentation_md TEXT NOT NULL DEFAULT '',
  credits_md       TEXT NOT NULL DEFAULT '',
  status           TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','current','archived')),
  hero_media_id    INTEGER REFERENCES media(id) ON DELETE SET NULL,
  plan_media_id    INTEGER REFERENCES media(id) ON DELETE SET NULL,
  created_at       TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

-- People are global so that returning artists keep one profile across editions.
CREATE TABLE IF NOT EXISTS people (
  id               INTEGER PRIMARY KEY,
  slug             TEXT NOT NULL UNIQUE,
  name             TEXT NOT NULL,
  sort_name        TEXT NOT NULL DEFAULT '',
  country          TEXT NOT NULL DEFAULT '',
  affiliation      TEXT NOT NULL DEFAULT '',
  website          TEXT NOT NULL DEFAULT '',
  bio_md           TEXT NOT NULL DEFAULT '',
  photo_media_id   INTEGER REFERENCES media(id) ON DELETE SET NULL,
  contact_private  TEXT NOT NULL DEFAULT '',
  notes_private    TEXT NOT NULL DEFAULT '',
  created_at       TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Team / curators / organisers credited for an edition (participants are derived from works + events)
CREATE TABLE IF NOT EXISTS edition_people (
  id          INTEGER PRIMARY KEY,
  edition_id  INTEGER NOT NULL REFERENCES editions(id) ON DELETE CASCADE,
  person_id   INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  role        TEXT NOT NULL DEFAULT '',
  sort        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS works (
  id                INTEGER PRIMARY KEY,
  edition_id        INTEGER NOT NULL REFERENCES editions(id) ON DELETE CASCADE,
  slug              TEXT NOT NULL,
  title             TEXT NOT NULL,
  title_note        TEXT NOT NULL DEFAULT '',
  room              TEXT NOT NULL DEFAULT '',
  location          TEXT NOT NULL DEFAULT '',
  medium            TEXT NOT NULL DEFAULT '',
  year              TEXT NOT NULL DEFAULT '',
  summary           TEXT NOT NULL DEFAULT '',
  description_md    TEXT NOT NULL DEFAULT '',
  documentation_md  TEXT NOT NULL DEFAULT '',
  technical_private TEXT NOT NULL DEFAULT '',
  cover_media_id    INTEGER REFERENCES media(id) ON DELETE SET NULL,
  sort              INTEGER NOT NULL DEFAULT 0,
  published         INTEGER NOT NULL DEFAULT 1,
  created_at        TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at        TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (edition_id, slug)
);

CREATE TABLE IF NOT EXISTS work_people (
  work_id   INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  sort      INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (work_id, person_id)
);

-- kind: talk | concert | listening | walk | opening | workshop | other
CREATE TABLE IF NOT EXISTS events (
  id                INTEGER PRIMARY KEY,
  edition_id        INTEGER NOT NULL REFERENCES editions(id) ON DELETE CASCADE,
  slug              TEXT NOT NULL,
  kind              TEXT NOT NULL DEFAULT 'talk',
  title             TEXT NOT NULL,
  credit_line       TEXT NOT NULL DEFAULT '',
  date              TEXT,
  start_time        TEXT NOT NULL DEFAULT '',
  end_time          TEXT NOT NULL DEFAULT '',
  location          TEXT NOT NULL DEFAULT '',
  summary           TEXT NOT NULL DEFAULT '',
  description_md    TEXT NOT NULL DEFAULT '',
  documentation_md  TEXT NOT NULL DEFAULT '',
  technical_private TEXT NOT NULL DEFAULT '',
  cover_media_id    INTEGER REFERENCES media(id) ON DELETE SET NULL,
  sort              INTEGER NOT NULL DEFAULT 0,
  published         INTEGER NOT NULL DEFAULT 1,
  created_at        TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at        TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (edition_id, slug)
);

CREATE TABLE IF NOT EXISTS event_people (
  event_id  INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  sort      INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (event_id, person_id)
);

-- Free pages. edition_id NULL = festival-wide page (e.g. "About").
CREATE TABLE IF NOT EXISTS pages (
  id          INTEGER PRIMARY KEY,
  edition_id  INTEGER REFERENCES editions(id) ON DELETE CASCADE,
  slug        TEXT NOT NULL,
  title       TEXT NOT NULL,
  body_md     TEXT NOT NULL DEFAULT '',
  in_nav      INTEGER NOT NULL DEFAULT 0,
  sort        INTEGER NOT NULL DEFAULT 0,
  published   INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS pages_slug ON pages (IFNULL(edition_id, 0), slug);

-- Every uploaded file (or external link).
-- kind: image | video | audio | document | link | other
-- phase: asset (promo, plans, press, proposals) | documentation (post-facto photos, recordings)
CREATE TABLE IF NOT EXISTS media (
  id            INTEGER PRIMARY KEY,
  edition_id    INTEGER REFERENCES editions(id) ON DELETE SET NULL,
  filename      TEXT NOT NULL DEFAULT '',
  original_name TEXT NOT NULL DEFAULT '',
  mime          TEXT NOT NULL DEFAULT '',
  kind          TEXT NOT NULL DEFAULT 'other',
  size          INTEGER NOT NULL DEFAULT 0,
  width         INTEGER,
  height        INTEGER,
  external_url  TEXT NOT NULL DEFAULT '',
  title         TEXT NOT NULL DEFAULT '',
  caption       TEXT NOT NULL DEFAULT '',
  credit        TEXT NOT NULL DEFAULT '',
  tags          TEXT NOT NULL DEFAULT '',
  phase         TEXT NOT NULL DEFAULT 'asset' CHECK (phase IN ('asset','documentation')),
  public        INTEGER NOT NULL DEFAULT 1,
  created_at    TEXT NOT NULL DEFAULT (datetime('now')),
  uploaded_by   INTEGER REFERENCES users(id) ON DELETE SET NULL
);

-- Attach any media to any record: target_type in (edition, work, event, person, page)
CREATE TABLE IF NOT EXISTS media_links (
  id          INTEGER PRIMARY KEY,
  media_id    INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
  target_type TEXT NOT NULL,
  target_id   INTEGER NOT NULL,
  sort        INTEGER NOT NULL DEFAULT 0,
  UNIQUE (media_id, target_type, target_id)
);
CREATE INDEX IF NOT EXISTS media_links_target ON media_links (target_type, target_id);

-- Partners and funders of an edition, shown with linked logos in its credits. role: partner | funder
CREATE TABLE IF NOT EXISTS partners (
  id            INTEGER PRIMARY KEY,
  edition_id    INTEGER NOT NULL REFERENCES editions(id) ON DELETE CASCADE,
  role          TEXT NOT NULL DEFAULT 'partner' CHECK (role IN ('partner','funder')),
  name          TEXT NOT NULL DEFAULT '',
  url           TEXT NOT NULL DEFAULT '',
  logo_media_id INTEGER REFERENCES media(id) ON DELETE SET NULL,
  sort          INTEGER NOT NULL DEFAULT 0
);

-- Lightweight change log (who edited what)
CREATE TABLE IF NOT EXISTS activity (
  id         INTEGER PRIMARY KEY,
  user_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
  action     TEXT NOT NULL,
  target     TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
