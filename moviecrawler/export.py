"""Export the showtime database to a compact JSON file for the static web page."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import db

TZ = ZoneInfo("Asia/Taipei")


def build(conn) -> dict:
    """Compact layout: theaters / movies / versions are lists, and each show is
    [theater_index, movie_index, "YYYY-MM-DD HH:MM", version_index] sorted by time."""
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    rows = conn.execute(
        """SELECT s.theater_id, s.movie_id, s.start_at, s.version
           FROM showtimes s WHERE s.show_date >= ?
           ORDER BY s.start_at, s.theater_id, s.movie_id""",
        (today,),
    ).fetchall()

    theaters = conn.execute(
        """SELECT t.id, t.name, t.city, t.address, t.phone, t.url,
                  MAX(s.show_date) AS last_date
           FROM theaters t LEFT JOIN showtimes s ON s.theater_id=t.id AND s.show_date >= ?
           GROUP BY t.id ORDER BY t.city <> ?, t.name""",
        (today, db.DEFAULT_CITY),
    ).fetchall()
    used_movies = {r["movie_id"] for r in rows}
    movies = [m for m in conn.execute("SELECT id, title, runtime_min FROM movies ORDER BY title")
              if m["id"] in used_movies]

    t_idx = {t["id"]: i for i, t in enumerate(theaters)}
    m_idx = {m["id"]: i for i, m in enumerate(movies)}
    versions = sorted({r["version"] for r in rows})
    v_idx = {v: i for i, v in enumerate(versions)}

    run = db.last_run(conn)
    return {
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "source": "開眼電影網 atmovies.com.tw",
        "default_city": db.DEFAULT_CITY,
        "last_run": dict(run) if run else None,
        "theaters": [dict(t) for t in theaters],
        "movies": [{"id": m["id"], "title": m["title"], "runtime_min": m["runtime_min"]} for m in movies],
        "versions": versions,
        "shows": [[t_idx[r["theater_id"]], m_idx[r["movie_id"]], r["start_at"], v_idx[r["version"]]]
                  for r in rows],
    }


def export(out: Path | str, db_path=db.DEFAULT_DB) -> dict:
    data = build(db.connect(db_path))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(out)
    return {"theaters": len(data["theaters"]), "movies": len(data["movies"]),
            "shows": len(data["shows"]), "bytes": out.stat().st_size}
