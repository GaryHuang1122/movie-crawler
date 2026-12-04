"""Crawl atmovies.com.tw showtimes for one area (default a02 = 臺北市)."""
from __future__ import annotations

import logging
import random
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

import requests

from . import db
from .parser import parse_area_page, parse_theater_page

BASE = "https://www.atmovies.com.tw"
TZ = ZoneInfo("Asia/Taipei")
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) movie-crawler/0.1 (personal use)"

log = logging.getLogger(__name__)


class Fetcher:
    def __init__(self, delay: float = 1.5, retries: int = 3, timeout: float = 20):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = USER_AGENT
        self.delay, self.retries, self.timeout = delay, retries, timeout
        self._last = 0.0

    def get(self, path: str) -> str:
        for attempt in range(1, self.retries + 1):
            wait = self.delay + random.uniform(0, 0.5) - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                r = self.s.get(BASE + path, timeout=self.timeout)
                r.raise_for_status()
                r.encoding = "utf-8"
                return r.text
            except requests.RequestException as e:
                log.warning("GET %s failed (attempt %d/%d): %s", path, attempt, self.retries, e)
                if attempt == self.retries:
                    raise
                time.sleep(2 ** attempt)
        raise RuntimeError("unreachable")


def crawl(area: str = "a02", db_path=db.DEFAULT_DB, days: int = 7,
          delay: float = 1.5, limit: int | None = None) -> dict:
    conn = db.connect(db_path)
    today = datetime.now(TZ).date()
    started = datetime.now().isoformat(timespec="seconds")
    run_id = conn.execute("INSERT INTO crawl_runs(started_at, status) VALUES (?, 'running')",
                          (started,)).lastrowid
    conn.commit()

    f = Fetcher(delay=delay)
    theaters = parse_area_page(f.get(f"/showtime/{area}/"))
    if limit:
        theaters = theaters[:limit]
    log.info("area %s: %d theaters", area, len(theaters))

    stats = dict(theaters_total=len(theaters), theaters_ok=0, pages_ok=0, pages_failed=0, showtimes=0)
    for i, th in enumerate(theaters, 1):
        base = f"/showtime/{th.theater_id}/{area}/"
        try:
            page = parse_theater_page(f.get(base), th.theater_id)
        except Exception as e:  # noqa: BLE001
            log.error("[%d/%d] %s %s: %s", i, len(theaters), th.theater_id, th.name, e)
            stats["pages_failed"] += 1
            continue
        db.upsert_theater(conn, th.theater_id, area, page.name or th.name,
                          page.address, page.phone, BASE + base)

        # The undated page is today's schedule; dated links cover the following days.
        pages = {today: page}
        for ds in page.date_links:
            d = date(int(ds[:4]), int(ds[4:6]), int(ds[6:]))
            if d == today or (d - today).days >= days or d < today:
                continue
            try:
                pages[d] = parse_theater_page(f.get(f"{base}{ds}/"), th.theater_id)
            except Exception as e:  # noqa: BLE001
                log.error("%s %s %s: %s", th.theater_id, th.name, ds, e)
                stats["pages_failed"] += 1

        n_theater = 0
        for d, p in pages.items():
            n_theater += db.replace_day(conn, th.theater_id, d, p.showings)
            stats["pages_ok"] += 1
        conn.commit()
        stats["theaters_ok"] += 1
        stats["showtimes"] += n_theater
        log.info("[%d/%d] %s %s: %d days, %d showtimes",
                 i, len(theaters), th.theater_id, page.name, len(pages), n_theater)

    db.prune_before(conn, today)
    status = "ok" if stats["pages_failed"] == 0 else "partial"
    if stats["theaters_ok"] == 0:
        status = "failed"
    conn.execute(
        """UPDATE crawl_runs SET finished_at=?, theaters_total=?, theaters_ok=?, pages_ok=?,
             pages_failed=?, showtimes=?, status=? WHERE id=?""",
        (datetime.now().isoformat(timespec="seconds"), stats["theaters_total"], stats["theaters_ok"],
         stats["pages_ok"], stats["pages_failed"], stats["showtimes"], status, run_id),
    )
    conn.commit()
    conn.close()
    stats["status"] = status
    return stats
