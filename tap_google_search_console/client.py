import json
from datetime import datetime, timedelta, timezone
from typing import Any, List, Union
from urllib.parse import quote

import backoff
import requests
import singer
from requests.exceptions import ConnectionError, Timeout
from singer import metrics, utils

from .exceptions import (
    GoogleQuotaExceededError,
    GoogleRateLimitExceeded,
    Server5xxError,
    raise_for_error,
)

# The Search Console API's own host (www.googleapis.com/webmasters/v3 is its older alias).
BASE_URL = "https://searchconsole.googleapis.com/webmasters/v3"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
LOGGER = singer.get_logger()

# set default timeout of 300 seconds
REQUEST_TIMEOUT = 300


def site_list(site_urls: Union[str, List[str], None]) -> List[str]:
    """The configured properties: a list, or one comma-separated string (the tap's original form).
    Domain properties are sc-domain:example.com, URL-prefix properties https://www.example.com/."""
    if isinstance(site_urls, (list, tuple)):
        values = [str(s).strip() for s in site_urls]
    else:
        values = [s.strip() for s in str(site_urls or "").split(",")]
    return list(dict.fromkeys(v for v in values if v))


class GoogleClient:  # pylint: disable=too-many-instance-attributes
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        site_urls: Union[str, List[str]],
        user_agent=None,
        timeout=REQUEST_TIMEOUT,
    ):

        self.__client_id, self.__client_secret, self.__refresh_token = (client_id, client_secret, refresh_token)
        self.__site_urls, self.__user_agent = site_list(site_urls), user_agent
        self.__access_token, self.__expires, self.base_url = None, None, None
        self.__session = requests.Session()

        try:
            self.request_timeout = REQUEST_TIMEOUT if timeout in (None, 0, "0", "0.0") else float(timeout)
        except ValueError:
            self.request_timeout = REQUEST_TIMEOUT

    @property
    def site_urls(self) -> List[str]:
        return list(self.__site_urls)

    def check_sites_access(self) -> None:
        """Each configured property answers a one-day query (a property the sign-in can't read
        fails discovery with its HTTP status)."""
        day = (datetime.now(timezone.utc) - timedelta(days=5)).strftime("%Y-%m-%d")
        body = json.dumps({"startDate": day, "endDate": day, "rowLimit": 1})
        for site_url in self.__site_urls:
            self.post(f"sites/{quote(site_url, safe='')}/searchAnalytics/query", data=body)

    @backoff.on_exception(backoff.expo, (Server5xxError, ConnectionError, Timeout), max_tries=5, factor=2)
    def __enter__(self):
        self.get_access_token()
        return self

    def __exit__(self, exception_type, exception_value, traceback):
        self.__session.close()

    def get_access_token(self) -> None:
        """Performs authentication and the access token if expired."""

        if self.__access_token and self.__expires > datetime.now(timezone.utc):
            return
        headers = {"User-Agent": self.__user_agent or ""}
        response = self.__session.post(
            url=GOOGLE_TOKEN_URI,
            headers=headers,
            data={
                "grant_type": "refresh_token",
                "client_id": self.__client_id,
                "client_secret": self.__client_secret,
                "refresh_token": self.__refresh_token,
            },
            timeout=self.request_timeout,
        )

        if response.status_code != 200:
            raise_for_error(response)

        data = response.json()
        self.__access_token = data["access_token"]
        # Refreshed a minute early, so a long query never goes out on an expiring token.
        self.__expires = utils.now() + timedelta(seconds=max(int(data["expires_in"]) - 60, 0))

        LOGGER.info("Authorized, token expires = %s", self.__expires)

    # Backoff for 15 minutes in case of Quota Exceeded error
    @backoff.on_exception(backoff.constant, GoogleQuotaExceededError, max_tries=2, interval=900, jitter=None)
    # backoff for 5 times, with 10 seconds consistent interval
    @backoff.on_exception(backoff.constant, Timeout, max_tries=5, interval=10, jitter=None)
    @backoff.on_exception(
        backoff.expo, (Server5xxError, ConnectionError, GoogleRateLimitExceeded), max_tries=7, factor=3
    )
    @utils.ratelimit(1200, 60)
    def request(self, method: str, path: str = None, url: str = None, **kwargs) -> Any:
        """Wrapper method around request.sessions get/post method using the
        session object of the GoogleClient Object."""

        # TODO: Consolidate multiple backoff decorators
        self.get_access_token()
        url = url or f"{self.base_url or BASE_URL}/{path}"

        endpoint, kwargs["headers"] = kwargs.get("endpoint", None), kwargs.get("headers", {})
        kwargs.pop("endpoint", None)

        kwargs["headers"]["Authorization"] = f"Bearer {self.__access_token}"
        if self.__user_agent:
            kwargs["headers"]["User-Agent"] = self.__user_agent
        if method == "POST":
            kwargs["headers"]["Content-Type"] = "application/json"

        with metrics.http_request_timer(endpoint) as timer:
            response = self.__session.request(method, url, timeout=self.request_timeout, **kwargs)
            timer.tags[metrics.Tag.http_status_code] = response.status_code

        if response.status_code != 200:
            raise_for_error(response)

        return response.json()

    def get(self, path: str, **kwargs) -> Any:
        """wrapper for get method."""
        return self.request("GET", path=path, **kwargs)

    def post(self, path: str, **kwargs) -> Any:
        """wrapper for post method."""
        return self.request("POST", path=path, **kwargs)
