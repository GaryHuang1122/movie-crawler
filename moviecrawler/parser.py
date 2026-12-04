"""Pure HTML parsers for atmovies.com.tw showtime pages (no network access)."""
from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

THEATER_HREF = re.compile(r"^/showtime/(t\d{2}[a-z]\d{2})/(a\d{2})/$")
DATE_HREF = re.compile(r"^/showtime/(t\d{2}[a-z]\d{2})/(a\d{2})/(\d{8})/$")
MOVIE_HREF = re.compile(r"/movie/([a-z0-9]+)/")
TIME_RE = re.compile(r"^(\d{1,2})[：:](\d{2})$")
RUNTIME_RE = re.compile(r"片長[：:]\s*(\d+)\s*分")


@dataclass
class TheaterLink:
    theater_id: str
    area: str
    name: str


@dataclass
class Showing:
    movie_id: str
    title: str
    runtime_min: int | None
    version: str
    time: str  # "HH:MM" as printed on the page (may be >= 24:00 is not used; early hours kept as-is)


@dataclass
class TheaterPage:
    theater_id: str
    name: str
    address: str
    phone: str
    date_links: list[str]  # YYYYMMDD strings found on the page
    showings: list[Showing]


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def parse_area_page(html: str) -> list[TheaterLink]:
    """Return the theaters listed on an area page such as /showtime/a02/."""
    soup = _soup(html)
    seen: dict[str, TheaterLink] = {}
    for a in soup.find_all("a", href=THEATER_HREF):
        m = THEATER_HREF.match(a["href"])
        tid, area = m.group(1), m.group(2)
        name = a.get_text(" ", strip=True)
        if not name:
            # Name is also available in the onMouseOver status text: 【name】戲院時間表
            mo = re.search(r"【(.+?)】", a.get("onmouseover", ""))
            name = mo.group(1) if mo else tid
        if tid not in seen:
            seen[tid] = TheaterLink(tid, area, name)
    return list(seen.values())


def _normalize_time(text: str) -> str | None:
    m = TIME_RE.match(text.strip())
    if not m:
        return None
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def parse_theater_page(html: str, theater_id: str) -> TheaterPage:
    soup = _soup(html)

    h2 = soup.find("h2")
    name = h2.get_text(strip=True) if h2 else theater_id
    address = phone = ""
    for li in soup.find_all("li"):
        text = li.get_text(" ", strip=True)
        if not address and text.startswith("地址"):
            address = re.sub(r"\s*\(地圖\)\s*$", "", text.split(":", 1)[-1].split("：", 1)[-1]).strip()
        elif not phone and text.startswith("電話"):
            phone = text.split(":", 1)[-1].split("：", 1)[-1].strip()

    date_links = sorted({
        DATE_HREF.match(a["href"]).group(3)
        for a in soup.find_all("a", href=DATE_HREF)
        if DATE_HREF.match(a["href"]).group(1) == theater_id
    })

    showings: list[Showing] = []
    for table in soup.find_all("ul", id="theaterShowtimeTable"):
        title_li = table.find("li", class_="filmTitle")
        if not title_li:
            continue
        a = title_li.find("a", href=MOVIE_HREF)
        title = title_li.get_text(strip=True)
        movie_id = MOVIE_HREF.search(a["href"]).group(1) if a else title

        runtime = None
        m = RUNTIME_RE.search(table.get_text(" ", strip=True))
        if m:
            runtime = int(m.group(1))

        # Each inner <ul> holds an optional filmVersion followed by time <li>s.
        for ul in table.find_all("ul"):
            version = ""
            vli = ul.find("li", class_="filmVersion")
            if vli:
                version = vli.get_text(strip=True)
            for li in ul.find_all("li", recursive=False):
                if li.get("class"):
                    continue
                t = _normalize_time(li.get_text(strip=True))
                if t:
                    showings.append(Showing(movie_id, title, runtime, version, t))

    return TheaterPage(theater_id, name, address, phone, date_links, showings)
