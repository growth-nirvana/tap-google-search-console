from typing import Dict, Iterator

from singer.logger import get_logger

from tap_google_search_console.exceptions import GoogleError
from tap_google_search_console.helpers import encode_and_format_url, transform_json

from .abstract import FullTableStream, log_request_failure

LOGGER = get_logger()


class Sites(FullTableStream):
    """Each configured property and the sign-in's permission level on it."""

    tap_stream_id = "sites"
    key_properties = ["site_url"]

    data_key = "site_entry"
    path = "sites/{}"

    def get_records(self) -> Iterator[Dict]:
        records = []
        for site in self.get_site_url():
            try:
                records.append(self.client.get(encode_and_format_url(site, self.path), endpoint=self.tap_stream_id))
            except GoogleError as exc:
                log_request_failure(exc, self.tap_stream_id, site, {})
                raise
        yield from transform_json({self.data_key: records}, self.tap_stream_id).get(self.data_key, [])
