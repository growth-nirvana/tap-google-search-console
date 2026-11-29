from typing import Dict, Iterator

from singer.logger import get_logger

from tap_google_search_console.exceptions import GoogleError, GoogleForbiddenError, GoogleNotFoundError
from tap_google_search_console.helpers import encode_and_format_url, transform_json

from .abstract import FullTableStream, log_request_failure

LOGGER = get_logger()


class Sitemaps(FullTableStream):
    """Every sitemap submitted for each property (domain properties too)."""

    tap_stream_id = "sitemaps"
    key_properties = ["site_url", "path"]

    data_key = "sitemap"
    path = "sites/{}/sitemaps"

    def get_records(self) -> Iterator[Dict]:
        for site in self.get_site_url():
            path = encode_and_format_url(site, self.path)
            try:
                data = self.client.get(path, endpoint=self.tap_stream_id)
            except (GoogleForbiddenError, GoogleNotFoundError) as exc:
                # A property whose owner hasn't granted sitemap access (restricted users) has no
                # sitemaps to list; its reports still sync.
                LOGGER.warning("Skipping sitemaps of %s: %s", site, exc)
                continue
            except GoogleError as exc:
                log_request_failure(exc, self.tap_stream_id, site, {})
                raise
            if not data or self.data_key not in data:
                continue
            yield from transform_json(data, self.tap_stream_id, site=site, path=self.data_key).get(self.data_key, [])
