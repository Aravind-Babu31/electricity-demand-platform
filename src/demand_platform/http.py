"""One shared way to call a website: timeouts, retries and clear errors."""

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# (seconds to connect, seconds to wait for data). Without a timeout, a stuck
# connection could hang the daily job forever.
TIMEOUT = (10, 60)


class FetchError(Exception):
    """The site could not be reached, or its answer cannot be trusted."""


def make_session() -> requests.Session:
    """Retry only problems that may pass: rate limits (429) and server errors (5xx).

    A 400 or 403 means our request is wrong or refused, so retrying would not help.
    """
    retry = Retry(
        total=4,
        backoff_factor=1,  # wait a little longer before each retry
        status_forcelist=[429, 500, 502, 503, 504],
        # Both calls only read data, so repeating them is safe. Grid-India's file
        # search is a POST, which is why POST is listed.
        allowed_methods=["GET", "POST"],
        raise_on_status=False,
        # A server can ask us to wait for hours before retrying (Open-Meteo does this
        # when its daily limit is used up). Fail quickly instead of hanging.
        respect_retry_after_header=False,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def request(session: requests.Session, method: str, url: str, **kwargs) -> requests.Response:
    try:
        response = session.request(method, url, timeout=TIMEOUT, **kwargs)
    except requests.RequestException as error:
        raise FetchError(f"Request failed: {error}") from error
    if not response.ok:
        raise FetchError(f"HTTP {response.status_code}: {response.text[:300]}")
    return response


def request_json(session: requests.Session, method: str, url: str, **kwargs):
    response = request(session, method, url, **kwargs)
    try:
        return response.json()
    except ValueError:
        raise FetchError(f"Reply was not JSON: {response.text[:300]}") from None
