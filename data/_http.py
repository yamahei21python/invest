"""data/_http — 共通HTTPクライアント。

KabutanScraper / FinvizScraper で重複していた tenacity リトライ + Session
初期化パターンを1箇所に集約。
"""
from __future__ import annotations

import logging
import requests
from tenacity import retry, stop_after_attempt, wait_exponential

logger = logging.getLogger(__name__)

_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


def create_session(user_agent: str = _DEFAULT_UA) -> requests.Session:
    """リトライ付き HTTP セッションを作成。

    Args:
        user_agent: User-Agent ヘッダー。

    Returns:
        requests.Session インスタンス。
    """
    session = requests.Session()
    session.headers.update({"User-Agent": user_agent})
    return session


@retry(
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    retry_error_callback=lambda _: None,
)
def fetch_with_retry(
    session: requests.Session,
    url: str,
    *,
    label: str = "request",
    timeout: int = 30,
) -> requests.Response | None:
    """tenacity で 429/500 系をリトライして HTTP GET。

    Args:
        session: requests.Session。
        url: リクエスト URL。
        label: ログ用ラベル。
        timeout: タイムアウト秒数。

    Returns:
        Response、全失敗時は None。
    """
    try:
        resp = session.get(url, timeout=timeout)
        resp.raise_for_status()
        return resp
    except requests.RequestException as e:
        logger.warning("%s failed: %s — %s", label, url, e)
        raise
