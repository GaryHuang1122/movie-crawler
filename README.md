# movie-crawler

臺北電影場次查詢：爬取[開眼電影網](https://www.atmovies.com.tw/)臺北地區各影城未來 7 天的場次，可依電影、影城、時段查詢。

- 網頁：https://garyhuang1122.github.io/movie-crawler/
- 資料每天 00:37、06:17、13:17（臺灣時間）由 GitHub Actions 自動更新，實際場次以各影城公告為準。
- 預設只顯示臺北市影城（開眼的「台北」包含新北市，可在網頁勾選「包含新北市」）。

## 本機使用

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m moviecrawler crawl            # 爬取（約 10 分鐘，請求間隔 1.5 秒）
.venv/bin/python -m moviecrawler movie 柯南        # 給定電影 → 影城與時段
.venv/bin/python -m moviecrawler theater 信義威秀  # 給定影城 → 電影與時段
.venv/bin/python -m moviecrawler time --date 2026-12-06 --from 19:00 --to 22:00
.venv/bin/python -m moviecrawler export           # 輸出 site/data/showtimes.json
cd site && python3 -m http.server                 # 預覽靜態網頁
```

## 結構

| 路徑 | 內容 |
|---|---|
| `moviecrawler/parser.py` | 解析開眼影城列表與影城場次頁 |
| `moviecrawler/crawler.py` | 爬取流程（限速、重試） |
| `moviecrawler/db.py` | SQLite 儲存與查詢 |
| `moviecrawler/export.py` | 輸出網頁用的精簡 JSON |
| `site/` | GitHub Pages 靜態網頁（瀏覽器端篩選） |
| `.github/workflows/crawl.yml` | 定時爬取、更新資料、部署 Pages |
| `PLANS.md`, `plans/` | 開發方案與進度紀錄 |
