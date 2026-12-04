#!/usr/bin/env bash
# Daily crawl wrapper: writes a dated log and an exit-code file.
cd "$(dirname "$0")"
mkdir -p logs
stamp=$(date +%F_%H%M)
.venv/bin/python -m moviecrawler crawl > "logs/crawl-$stamp.log" 2>&1
code=$?
echo "$code" > "logs/crawl-$stamp.exit"
ln -sf "crawl-$stamp.log" logs/crawl-latest.log
# keep 30 days of logs
find logs -name 'crawl-20*' -mtime +30 -delete
exit $code
