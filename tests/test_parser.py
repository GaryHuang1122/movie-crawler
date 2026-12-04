from datetime import date
from pathlib import Path

from moviecrawler import db
from moviecrawler.parser import Showing, parse_area_page, parse_theater_page

FIX = Path(__file__).parent / "fixtures"


def test_area_page_lists_taipei_theaters():
    theaters = parse_area_page((FIX / "area_a02.html").read_text(encoding="utf-8"))
    ids = {t.theater_id for t in theaters}
    assert len(theaters) >= 35
    assert "t02a01" in ids
    assert all(t.area == "a02" for t in theaters)
    assert any("信義威秀" in t.name for t in theaters)


def test_theater_page_parses_header_dates_and_showings():
    page = parse_theater_page((FIX / "theater_t02a01.html").read_text(encoding="utf-8"), "t02a01")
    assert page.name == "台北信義威秀"
    assert "松壽路" in page.address
    assert len(page.date_links) == 6
    assert page.showings
    cat = [s for s in page.showings if s.title == "戴帽子的貓"]
    eng = sorted(s.time for s in cat if s.version == "英語版")
    assert eng == ["12:40", "17:00", "19:10", "21:20"]
    assert all(s.runtime_min == 107 for s in cat)
    assert all(len(s.time) == 5 and s.time[2] == ":" for s in page.showings)


def test_start_at_late_night_rolls_over():
    assert db.start_at(date(2026, 12, 5), "21:20") == "2026-12-05 21:20"
    assert db.start_at(date(2026, 12, 5), "00:30") == "2026-12-06 00:30"
    assert db.start_at(date(2026, 12, 5), "25:10") == "2026-12-06 01:10"


def test_replace_day_and_search(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.upsert_theater(conn, "t1", "a02", "台北信義威秀", "台北市信義區松壽路16號")
    db.upsert_theater(conn, "t2", "a02", "國賓大戲院", "台北市萬華區成都路88號")
    db.upsert_theater(conn, "t3", "a02", "板橋大遠百威秀影城", "新北市板橋區新站路28號")
    d = date(2030, 1, 1)
    db.replace_day(conn, "t1", d, [Showing("m1", "名偵探柯南 第30號殺人事件", 93, "", "19:00"),
                                   Showing("m2", "哥吉拉-0.0", 135, "IMAX", "21:00")])
    db.replace_day(conn, "t2", d, [Showing("m1", "名偵探柯南 第30號殺人事件", 93, "", "10:00")])
    db.replace_day(conn, "t3", d, [Showing("m1", "名偵探柯南 第30號殺人事件", 93, "", "11:00")])
    from datetime import datetime
    s, e = datetime(2030, 1, 1), datetime(2030, 1, 2)
    assert len(db.search(conn, movie="柯南", start=s, end=e)) == 2  # 臺北市 only by default
    assert len(db.search(conn, movie="柯南", start=s, end=e, city=None)) == 3
    assert len(db.search(conn, movie="哥吉拉 0.0", start=s, end=e)) == 1
    assert len(db.search(conn, theater="信義", start=s, end=e)) == 2
    assert len(db.search(conn, start=s, end=e, time_from="18:00", time_to="20:00")) == 1
    # Re-crawling a day replaces it (cancelled show disappears).
    db.replace_day(conn, "t1", d, [Showing("m2", "哥吉拉-0.0", 135, "IMAX", "21:00")])
    assert len(db.search(conn, theater="信義", start=s, end=e)) == 1


def test_export_roundtrip(tmp_path):
    import json
    from moviecrawler.export import export
    path = tmp_path / "e.db"
    conn = db.connect(path)
    db.upsert_theater(conn, "t1", "a02", "台北信義威秀", "台北市信義區松壽路16號")
    db.replace_day(conn, "t1", date(2099, 1, 1), [Showing("m1", "柯南", 93, "IMAX", "19:00"),
                                                  Showing("m1", "柯南", 93, "", "00:30")])
    conn.commit()
    info = export(tmp_path / "out.json", db_path=path)
    data = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert info["shows"] == 2 and data["default_city"] == "臺北市"
    ti, mi, start_at, vi = data["shows"][0]
    assert data["theaters"][ti]["name"] == "台北信義威秀" and data["movies"][mi]["title"] == "柯南"
    assert [s[2] for s in data["shows"]] == ["2099-01-01 19:00", "2099-01-02 00:30"]
    assert data["versions"][data["shows"][0][3]] == "IMAX"


def test_city_of():
    assert db.city_of("台北市信義區松壽路16、18號") == "臺北市"
    assert db.city_of("新北市板橋區新站路28號10樓") == "新北市"
    assert db.city_of("") == ""
