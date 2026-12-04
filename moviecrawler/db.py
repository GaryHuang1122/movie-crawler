"""SQLite storage and search queries."""
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "showtimes.db"

# Shows starting before this hour are listed under the previous day's schedule
# (late-night screenings), so their real start date is the next calendar day.
LATE_NIGHT_CUTOFF_HOUR = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS theaters (
    id TEXT PRIMARY KEY,
    area TEXT NOT NULL,
    name TEXT NOT NULL,
    city TEXT DEFAULT '',
    address TEXT DEFAULT '',
    phone TEXT DEFAULT '',
    url TEXT DEFAULT '',
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS movies (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    title_norm TEXT NOT NULL,
    runtime_min INTEGER,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS showtimes (
    theater_id TEXT NOT NULL REFERENCES theaters(id),
    movie_id TEXT NOT NULL REFERENCES movies(id),
    show_date TEXT NOT NULL,      -- schedule date as listed on the page (YYYY-MM-DD)
    show_time TEXT NOT NULL,      -- HH:MM as listed
    start_at TEXT NOT NULL,       -- actual start datetime (YYYY-MM-DD HH:MM)
    version TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'atmovies',
    crawled_at TEXT NOT NULL,
    PRIMARY KEY (theater_id, movie_id, show_date, show_time, version)
);
CREATE INDEX IF NOT EXISTS idx_show_start ON showtimes(start_at);
CREATE INDEX IF NOT EXISTS idx_show_movie ON showtimes(movie_id, start_at);
CREATE TABLE IF NOT EXISTS crawl_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    theaters_total INTEGER,
    theaters_ok INTEGER,
    pages_ok INTEGER,
    pages_failed INTEGER,
    showtimes INTEGER,
    status TEXT
);
"""


DEFAULT_CITY = "臺北市"


def city_of(address: str) -> str:
    """Return the city (縣市) of a Taiwanese address, normalizing 台 -> 臺."""
    m = re.match(r"\s*([台臺]?\S{1,2}[市縣])", address or "")
    return m.group(1).replace("台", "臺") if m else ""


def normalize_title(title: str) -> str:
    """Lower-case and strip whitespace/punctuation so partial matching is forgiving."""
    return re.sub(r"[\s\W_]+", "", title).lower()


def connect(path: Path | str = DEFAULT_DB) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(theaters)")}
    if "city" not in cols:  # migrate databases created before the city column existed
        conn.execute("ALTER TABLE theaters ADD COLUMN city TEXT DEFAULT ''")
    for tid, addr in conn.execute("SELECT id, address FROM theaters WHERE city='' OR city IS NULL").fetchall():
        conn.execute("UPDATE theaters SET city=? WHERE id=?", (city_of(addr), tid))
    conn.commit()
    return conn


def start_at(show_date: date, show_time: str) -> str:
    hh, mm = (int(x) for x in show_time.split(":"))
    d = show_date
    if hh >= 24:
        hh -= 24
        d += timedelta(days=1)
    elif hh < LATE_NIGHT_CUTOFF_HOUR:
        d += timedelta(days=1)
    return f"{d.isoformat()} {hh:02d}:{mm:02d}"


def upsert_theater(conn, tid, area, name, address="", phone="", url=""):
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        """INSERT INTO theaters(id, area, name, city, address, phone, url, updated_at)
           VALUES (?,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET area=excluded.area, name=excluded.name,
             city=CASE WHEN excluded.city<>'' THEN excluded.city ELSE theaters.city END,
             address=CASE WHEN excluded.address<>'' THEN excluded.address ELSE theaters.address END,
             phone=CASE WHEN excluded.phone<>'' THEN excluded.phone ELSE theaters.phone END,
             url=excluded.url, updated_at=excluded.updated_at""",
        (tid, area, name, city_of(address), address, phone, url, now),
    )


def replace_day(conn, theater_id: str, show_date: date, showings) -> int:
    """Replace all showtimes of one theater on one schedule date (snapshot semantics,
    so cancelled shows disappear)."""
    now = datetime.now().isoformat(timespec="seconds")
    ds = show_date.isoformat()
    conn.execute("DELETE FROM showtimes WHERE theater_id=? AND show_date=?", (theater_id, ds))
    n = 0
    for s in showings:
        conn.execute(
            """INSERT INTO movies(id, title, title_norm, runtime_min, updated_at) VALUES (?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET title=excluded.title, title_norm=excluded.title_norm,
                 runtime_min=COALESCE(excluded.runtime_min, movies.runtime_min),
                 updated_at=excluded.updated_at""",
            (s.movie_id, s.title, normalize_title(s.title), s.runtime_min, now),
        )
        cur = conn.execute(
            """INSERT OR IGNORE INTO showtimes(theater_id, movie_id, show_date, show_time,
                 start_at, version, crawled_at) VALUES (?,?,?,?,?,?,?)""",
            (theater_id, s.movie_id, ds, s.time, start_at(show_date, s.time), s.version, now),
        )
        n += cur.rowcount
    return n


def prune_before(conn, day: date) -> None:
    conn.execute("DELETE FROM showtimes WHERE show_date < ?", (day.isoformat(),))


# ---------------------------------------------------------------- queries

def _like(term: str) -> str:
    return f"%{normalize_title(term)}%"


def search(conn, movie: str | None = None, theater: str | None = None,
           start: datetime | None = None, end: datetime | None = None,
           time_from: str | None = None, time_to: str | None = None,
           version: str | None = None, city: str | None = DEFAULT_CITY) -> list[sqlite3.Row]:
    """Generic showtime search.

    movie / theater: partial, punctuation-insensitive match on the name.
    start / end: datetime window on the actual start time (default now .. now+7d).
    time_from / time_to: daily time-of-day window "HH:MM" (e.g. evening shows only).
    city: only theaters in this city (default 臺北市); None = all cities.
    """
    start = start or datetime.now()
    end = end or start + timedelta(days=7)
    sql = """SELECT s.start_at, s.show_date, s.show_time, s.version,
                    m.id AS movie_id, m.title, m.runtime_min,
                    t.id AS theater_id, t.name AS theater, t.city, t.address
             FROM showtimes s JOIN movies m ON m.id=s.movie_id JOIN theaters t ON t.id=s.theater_id
             WHERE s.start_at >= ? AND s.start_at < ?"""
    args: list = [start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M")]
    if movie:
        sql += " AND m.title_norm LIKE ?"
        args.append(_like(movie))
    if theater:
        sql += " AND lower(replace(t.name,' ','')) LIKE ?"
        args.append(f"%{theater.replace(' ', '').lower()}%")
    if city:
        sql += " AND t.city = ?"
        args.append(city)
    if version:
        sql += " AND s.version LIKE ?"
        args.append(f"%{version}%")
    if time_from:
        sql += " AND substr(s.start_at, 12, 5) >= ?"
        args.append(time_from)
    if time_to:
        sql += " AND substr(s.start_at, 12, 5) <= ?"
        args.append(time_to)
    sql += " ORDER BY s.start_at, t.name, m.title"
    return conn.execute(sql, args).fetchall()


def list_movies(conn, start: datetime | None = None, days: int = 7,
                city: str | None = DEFAULT_CITY) -> list[sqlite3.Row]:
    start = start or datetime.now()
    end = start + timedelta(days=days)
    return conn.execute(
        """SELECT m.id, m.title, m.runtime_min, COUNT(*) AS shows,
                  COUNT(DISTINCT s.theater_id) AS theaters
           FROM showtimes s JOIN movies m ON m.id=s.movie_id JOIN theaters t ON t.id=s.theater_id
           WHERE s.start_at >= ? AND s.start_at < ? AND (? IS NULL OR t.city = ?)
           GROUP BY m.id ORDER BY shows DESC""",
        (start.strftime("%Y-%m-%d %H:%M"), end.strftime("%Y-%m-%d %H:%M"), city, city),
    ).fetchall()


def list_theaters(conn, city: str | None = DEFAULT_CITY) -> list[sqlite3.Row]:
    """Theaters with their number of upcoming showtimes and last scheduled date."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    return conn.execute(
        """SELECT t.id, t.name, t.city, t.address, t.phone,
                  COUNT(s.movie_id) AS shows, MAX(s.show_date) AS last_date
           FROM theaters t LEFT JOIN showtimes s ON s.theater_id=t.id AND s.start_at >= ?
           WHERE (? IS NULL OR t.city = ?)
           GROUP BY t.id ORDER BY t.name""",
        (now, city, city),
    ).fetchall()


def last_run(conn) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM crawl_runs ORDER BY id DESC LIMIT 1").fetchone()
