"""One shared way to call an API: timeouts, retries, and errors that hide the key."""

import json

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# (seconds to connect, seconds to wait for data). Without a timeout, a stuck
# connection could hang the daily job forever.
TIMEOUT = (10, 60)


class FetchError(Exception):
    """The API could not be reached, or its answer cannot be trusted."""


def make_session() -> requests.Session:
    """Retry only problems that may pass: rate limits (429) and server errors (5xx).

    A 400 or 403 means our request or key is wrong, so retrying would not help.
    """
    retry = Retry(
        total=4,
        backoff_factor=1,  # wait a little longer before each retry
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        raise_on_status=False,
        # A server can ask us to wait for hours before retrying (Open-Meteo does this
        # when its daily limit is used up). Fail quickly instead of hanging.
        respect_retry_after_header=False,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def redact(text: str, secret: str | None) -> str:
    return text.replace(secret, "[REDACTED]") if secret else text


def get_json(
    session: requests.Session, url: str, params: dict, secret: str | None = None
) -> dict:
    """GET a URL and return its JSON object.

    EIA requires the key inside the URL, so the key can appear in error messages and
    could be echoed in a reply. We remove it from both before anything is shown or saved.
    """
    try:
        response = session.get(url, params=params, timeout=TIMEOUT)
    except requests.RequestException as error:
        # "from None" drops the original error, whose text contains the full URL.
        raise FetchError(redact(f"Request failed: {error}", secret)) from None

    body = redact(response.text, secret)
    if not response.ok:
        raise FetchError(f"HTTP {response.status_code}: {body[:300]}")

    try:
        payload = json.loads(body)
    except ValueError:
        raise FetchError(f"Reply was not JSON: {body[:300]}") from None
    if not isinstance(payload, dict):
        raise FetchError("Reply was not a JSON object")
    return payload
