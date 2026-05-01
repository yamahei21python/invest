"""scripts/test_finviz_gha.py — GHA環境でFinviz疎通確認用。

使用法:
    uv run python scripts/test_finviz_gha.py
"""
from __future__ import annotations

import logging
import os
import sys

# プロジェクトルートを sys.path に追加
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("finviz_test")


def main() -> None:
    logger.info("=== Finviz 疎通テスト開始 ===")

    # 1. HTTP GET テスト（生レスポンス確認）
    import requests

    url = "https://finviz.com/screener.ashx?v=111&s=ta_newhigh&f=sh_type_o&ft=4&o=-marketcap&r=1"
    logger.info("URL: %s", url)

    try:
        session = requests.Session()
        session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        })
        resp = session.get(url, timeout=30)
        logger.info("HTTP Status: %d", resp.status_code)
        logger.info("Content-Length: %s", resp.headers.get("Content-Length", "N/A"))
        logger.info("Response body length: %d chars", len(resp.text))

        # HTMLの先頭500文字
        logger.info("HTML preview (first 500 chars):\n%s", resp.text[:500])

        # Cloudflare チェック
        if "cloudflare" in resp.text.lower() or "cf-" in resp.headers.get("server", "").lower():
            logger.warning("*** Cloudflare detected! ***")
            logger.info("Server header: %s", resp.headers.get("server", "N/A"))
            # Cloudflare challenge ページの特徴
            if "challenge-platform" in resp.text or "cf-browser-verification" in resp.text:
                logger.error("Cloudflare challenge page detected — Finviz is BLOCKED from this IP")
        
        # CAPTCHA チェック
        if "captcha" in resp.text.lower():
            logger.error("CAPTCHA detected in response!")

    except Exception as e:
        logger.error("HTTP request failed: %s", e)
        logger.error("Finviz is UNREACHABLE from this environment")
        sys.exit(1)

    # 2. FinvizScraper テスト（パース含む）
    logger.info("--- FinvizScraper テスト ---")
    from data.store import DataStore
    from data.finviz import FinvizScraper
    import tempfile
    import os

    with tempfile.TemporaryDirectory() as tmpdir:
        store = DataStore(store_dir=tmpdir)
        fs = FinvizScraper(store, {"request_interval": 0})

        # high のみ1ページ取得
        url_high = fs._build_url("ta_newhigh", 1)
        logger.info("Fetching: %s", url_high)

        from data._http import fetch_with_retry
        resp2 = fetch_with_retry(fs.session, url_high, label="finviz_test")

        if resp2 is None:
            logger.error("fetch_with_retry returned None — all retries exhausted")
            logger.error("Finviz is BLOCKED or unreachable")
            sys.exit(1)

        logger.info("Response length: %d chars", len(resp2.text))

        # パース試行
        df = fs._parse_screener_table(resp2.text)
        if df.is_empty():
            logger.error("Parse result: EMPTY — no screener_table found in HTML")
            # HTML保存してデバッグ
            debug_path = os.path.join(tmpdir, "finviz_debug.html")
            with open(debug_path, "w") as f:
                f.write(resp2.text)
            logger.info("Debug HTML saved to: %s", debug_path)
            # table タグ数確認
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(resp2.text, "html.parser")
            tables = soup.find_all("table")
            logger.info("Tables found: %d", len(tables))
            for i, t in enumerate(tables):
                cls = t.get("class", [])
                rows = len(t.find_all("tr"))
                logger.info("  table[%d]: class=%s rows=%d", i, cls, rows)
        else:
            logger.info("Parse result: %d stocks", len(df))
            for row in df.head(5).iter_rows(named=True):
                logger.info(
                    "  %s %s (%s) mcap=%s",
                    row["code"], row["name"], row["sector"], row["market_cap"],
                )

    logger.info("=== テスト完了 ===")


if __name__ == "__main__":
    main()
