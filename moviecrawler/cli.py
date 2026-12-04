"""Command line interface.

  python -m moviecrawler crawl                       # crawl Taipei (a02), next 7 days
  python -m moviecrawler movie 柯南                  # where/when is a movie showing
  python -m moviecrawler theater 信義威秀            # what is showing at a theater
  python -m moviecrawler time --date 2026-12-06 --from 19:00 --to 22:00 [--movie X] [--theater Y]
  python -m moviecrawler movies | theaters | status
  python -m moviecrawler export --out site/data/showtimes.json
"""
from __future__ import annotations

import argparse
import logging
import sys
from collections import defaultdict
from datetime import datetime, timedelta

from . import db

WEEKDAYS = "一二三四五六日"


def _day_label(start_at: str) -> str:
    d = datetime.strptime(start_at[:10], "%Y-%m-%d")
    return f"{d:%m/%d}({WEEKDAYS[d.weekday()]})"


def _parse_date(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d")


def _city(args):
    return None if getattr(args, "all_cities", False) else db.DEFAULT_CITY


def _window(args) -> tuple[datetime, datetime]:
    if getattr(args, "date", None):
        start = _parse_date(args.date)
        return start, start + timedelta(days=1)
    start = datetime.now()
    return start, start + timedelta(days=args.days)


def _print_grouped(rows, outer: str, inner: str) -> None:
    """Print rows grouped by `outer` then `inner` key, with times per day on one line."""
    if not rows:
        print("（查無場次）")
        return
    tree: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for r in rows:
        inner_key = r[inner] + (f" [{r['version']}]" if r["version"] else "")
        tree[r[outer]][inner_key][_day_label(r["start_at"])].append(r["start_at"][11:])
    for o, sub in tree.items():
        print(f"■ {o}")
        for i, days in sub.items():
            print(f"  ▸ {i}")
            for day, times in days.items():
                print(f"      {day}  {' '.join(times)}")
        print()


def cmd_crawl(args):
    from .crawler import crawl
    stats = crawl(area=args.area, days=args.days, delay=args.delay, limit=args.limit)
    print(stats)
    return 0 if stats["status"] == "ok" else (1 if stats["status"] == "partial" else 2)


def cmd_movie(args):
    conn = db.connect()
    start, end = _window(args)
    rows = db.search(conn, movie=args.name, theater=args.theater, start=start, end=end,
                     time_from=args.time_from, time_to=args.time_to, version=args.version,
                     city=_city(args))
    _print_grouped(rows, "title", "theater")


def cmd_theater(args):
    conn = db.connect()
    start, end = _window(args)
    rows = db.search(conn, theater=args.name, movie=args.movie, start=start, end=end,
                     time_from=args.time_from, time_to=args.time_to, version=args.version,
                     city=_city(args))
    _print_grouped(rows, "theater", "title")


def cmd_time(args):
    conn = db.connect()
    start, end = _window(args)
    rows = db.search(conn, movie=args.movie, theater=args.theater, start=start, end=end,
                     time_from=args.time_from, time_to=args.time_to, version=args.version,
                     city=_city(args))
    if not rows:
        print("（查無場次）")
    for r in rows:
        v = f" [{r['version']}]" if r["version"] else ""
        print(f"{_day_label(r['start_at'])} {r['start_at'][11:]}  {r['title']}{v}  @ {r['theater']}")


def cmd_movies(args):
    for r in db.list_movies(db.connect(), days=args.days, city=_city(args)):
        print(f"{r['title']}  ({r['runtime_min'] or '?'}分)  {r['theaters']} 間影城 / {r['shows']} 場")


def cmd_theaters(args):
    for r in db.list_theaters(db.connect(), city=_city(args)):
        print(f"{r['id']}  {r['name']}  {r['shows']} 場（至 {r['last_date'] or '-'}）  {r['address']}")


def cmd_export(args):
    from .export import export
    print(export(args.out))


def cmd_status(args):
    r = db.last_run(db.connect())
    print(dict(r) if r else "尚未爬取")


def main(argv=None):
    p = argparse.ArgumentParser(prog="moviecrawler", description="臺北影城場次爬蟲與查詢")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("crawl", help="爬取場次")
    c.add_argument("--area", default="a02", help="開眼地區代碼（a02=臺北市）")
    c.add_argument("--days", type=int, default=7)
    c.add_argument("--delay", type=float, default=1.5, help="請求間隔秒數")
    c.add_argument("--limit", type=int, help="只爬前 N 間影城（測試用）")
    c.set_defaults(func=cmd_crawl)

    def add_filters(sp, *, movie=True, theater=True):
        sp.add_argument("--date", help="只看某天 YYYY-MM-DD")
        sp.add_argument("--days", type=int, default=7, help="從現在起幾天（預設 7）")
        sp.add_argument("--from", dest="time_from", help="每日開始時間下限 HH:MM")
        sp.add_argument("--to", dest="time_to", help="每日開始時間上限 HH:MM")
        sp.add_argument("--version", help="版本，例如 IMAX、英語")
        sp.add_argument("--all-cities", action="store_true", help="包含新北市等非臺北市影城")
        if movie:
            sp.add_argument("--movie", help="電影名稱（部分比對）")
        if theater:
            sp.add_argument("--theater", help="影城名稱（部分比對）")

    m = sub.add_parser("movie", help="給定電影，查影城與時段")
    m.add_argument("name")
    add_filters(m, movie=False)
    m.set_defaults(func=cmd_movie)

    t = sub.add_parser("theater", help="給定影城，查電影與時段")
    t.add_argument("name")
    add_filters(t, theater=False)
    t.set_defaults(func=cmd_theater)

    tm = sub.add_parser("time", help="給定時段，查場次")
    add_filters(tm)
    tm.set_defaults(func=cmd_time)

    ms = sub.add_parser("movies", help="列出上映中電影")
    ms.add_argument("--days", type=int, default=7)
    ms.add_argument("--all-cities", action="store_true")
    ms.set_defaults(func=cmd_movies)
    ts = sub.add_parser("theaters", help="列出影城")
    ts.add_argument("--all-cities", action="store_true")
    ts.set_defaults(func=cmd_theaters)
    sub.add_parser("status", help="最近一次爬取狀態").set_defaults(func=cmd_status)
    ex = sub.add_parser("export", help="輸出靜態網頁用的 JSON")
    ex.add_argument("--out", default="site/data/showtimes.json")
    ex.set_defaults(func=cmd_export)

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())
