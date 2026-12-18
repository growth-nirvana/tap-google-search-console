import copy
import json
import re
from abc import ABC, abstractmethod
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from singer import (
    Transformer,
    metadata,
    metrics,
    should_sync_field,
    utils,
    write_record,
    write_state,
)
from singer.logger import get_logger
from singer.metadata import get_standard_metadata

from tap_google_search_console.client import site_list
from tap_google_search_console.exceptions import GoogleError
from tap_google_search_console.helpers import encode_and_format_url, transform_json

LOGGER = get_logger()

# Every search type the Search Analytics API reports on.
SEARCH_TYPES = ("web", "image", "video", "news", "discover", "googleNews")
# Search Console's numbers arrive 2-3 days late and are restated: re-pull this many days.
DEFAULT_LOOKBACK_DAYS = 5
# Search Console keeps hourly numbers (dataState hourly_all) for about the last 10 days.
HOURLY_DAYS = 10
# (site, search type, data state, start, end) -> the days with impressions; shared by the
# reports of one run.
_DAYS_WITH_DATA: Dict[tuple, set] = {}
_HTTP_STATUS = re.compile(r"HTTP-error-code: (\d{3})")
_ERROR_REASONS = (
    ("quotaExceeded", "quota"),
    ("rateLimitExceeded", "quota"),
    ("Rate limit", "quota"),
    ("invalid_grant", "request_rejected"),
    ("permission", "permission_denied"),
)


def _day(value) -> date:
    """A date from YYYY-MM-DD or an ISO timestamp (bookmarks the original tap wrote)."""
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip()[:10])


def _instant(value) -> Optional[datetime]:
    """An ISO timestamp with its offset (Search Console's hour keys), or None."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def log_request_failure(exc: Exception, stream: str, site_url: str, body: Dict) -> None:
    """One REQUEST FAILED {json} line for the request the tap gave up on: the HTTP status, the
    stream, the property, the dates and rows asked for (never the token or the response)."""
    text = str(exc)
    found = _HTTP_STATUS.search(text)
    detail = {
        "tap": "tap-google-search-console",
        "stream": stream,
        "account_id": site_url[:64],
        "start_date": body.get("startDate"),
        "end_date": body.get("endDate"),
        "offset": body.get("startRow"),
        "limit": body.get("rowLimit"),
        "error": type(exc).__name__,
    }
    if found:
        detail["status"] = int(found.group(1))
    for marker, cause in _ERROR_REASONS:
        if marker.lower() in text.lower():
            detail["cause"] = cause
            break
    if "cause" not in detail and detail.get("status") == 403:
        detail["cause"] = "permission_denied"
    LOGGER.error("REQUEST FAILED %s", json.dumps({k: v for k, v in detail.items() if v is not None}))


class BaseStream(ABC):
    """Base class representing generic stream methods and meta-attributes."""

    @property
    @abstractmethod
    def replication_method(self) -> str:
        """Defines the sync mode of a stream."""

    @property
    @abstractmethod
    def forced_replication_method(self) -> str:
        """Defines the sync mode of a stream."""

    @property
    @abstractmethod
    def replication_key(self) -> str:
        """Defines the replication key for incremental sync mode of a
        stream."""

    @property
    @abstractmethod
    def valid_replication_keys(self) -> Tuple[str, str]:
        """Defines the replication key for incremental sync mode of a
        stream."""

    @property
    @abstractmethod
    def key_properties(self) -> Tuple[str, str]:
        """List of key properties for stream."""

    @property
    @abstractmethod
    def tap_stream_id(self) -> str:
        """The unique identifier for the stream.

        This is allowed to be different from the name of the stream in
        order to allow for sources that have duplicate stream names.
        """

    @abstractmethod
    def sync(self, state: Dict, schema: Dict, stream_metadata: Dict):
        """Performs Sync."""

    def __init__(self, client=None, config=None) -> None:
        self.client = client
        self.config = config

    @classmethod
    def get_metadata(cls, schema) -> Dict[str, str]:
        """Returns a `dict` for generating stream metadata."""
        return get_standard_metadata(**{
            "schema": schema,
            "key_properties": cls.key_properties,
            "valid_replication_keys": cls.valid_replication_keys,
            "replication_method": cls.replication_method or cls.forced_replication_method,
        }
                                         )

    def get_site_url(self) -> List[str]:
        return site_list(self.config.get("site_urls"))


class IncrementalTableStream(BaseStream, ABC):
    """A Search Analytics report: one query per property x search type x date window, paged by
    startRow, every row of each window written (the window's days are replaced downstream).

    Each run starts lookback_days (default 5) before the stream's bookmark for the property and
    search type, because Search Console's numbers arrive 2-3 days late and are restated, and
    ends on end_date (default today). With data_state "all" (the default) the latest days are
    the fresh, still incomplete numbers; each row says which (data_state final or fresh, from
    the response's metadata.firstIncompleteDate). The bookmark is the last day pulled.
    """

    replication_method = "INCREMENTAL"
    forced_replication_method = "INCREMENTAL"
    replication_key = "date"
    pagination = "body"
    sub_types = list(SEARCH_TYPES)
    # The API's largest page (rows per request).
    row_limit = 25000
    # Days per request. Reports by query or page ask for one day at a time: Search Console
    # returns at most 50,000 rows per day and search type, and only per single day queries is
    # that cap per day rather than per request.
    window_days = 30
    path = "sites/{}/searchAnalytics/query"
    data_key = "rows"
    dimension_list = []
    body_params = {}
    # By hour (dimension `hour`, dataState hourly_all): rows also get `date`, the hour's day.
    hourly = False

    # declaring this variable to keep track of number of
    # records processed per stream, per site, per sub_type
    records_extracted = 0

    @staticmethod
    def get_bookmark(state: Dict, stream: str, site: str, sub_type: str, default: Optional[str]) -> Optional[str]:
        """Fetches the bookmark from the state file for a given stream, site,
        sub_type."""

        if (state is None) or ("bookmarks" not in state):
            return default
        return state.get("bookmarks", {}).get(stream, {}).get(site, {}).get(sub_type, default)

    @property
    def lookback_days(self) -> int:
        """Days before the bookmark pulled again (ATTRIBUTION_DAYS was its old name)."""
        value = self.config.get("lookback_days")
        if value is None:
            value = self.config.get("ATTRIBUTION_DAYS")
        return max(int(DEFAULT_LOOKBACK_DAYS if value in (None, "") else value), 0)

    @property
    def data_state(self) -> str:
        value = str(self.config.get("data_state") or "all")
        if value not in ("all", "final"):
            raise ValueError(f"data_state must be 'all' or 'final', not {value!r}")
        return value

    def search_types(self) -> List[str]:
        """The configured search types this report can be asked for (the API refuses query for
        discover and googleNews, and device for discover)."""
        wanted = self.config.get("search_types") or list(SEARCH_TYPES)
        if isinstance(wanted, str):
            wanted = [s.strip() for s in wanted.split(",") if s.strip()]
        unknown = [s for s in wanted if s not in SEARCH_TYPES]
        if unknown:
            raise ValueError(f"search_types: unknown {', '.join(unknown)} (known: {', '.join(SEARCH_TYPES)})")
        return [s for s in self.sub_types if s in wanted]

    def end_day(self) -> date:
        if self.config.get("end_date"):
            return _day(self.config["end_date"])
        return datetime.now(timezone.utc).date()

    def start_day(self, state: Dict, site: str, sub_type: str) -> date:
        """The first day to pull: the bookmark less the lookback, never before start_date."""
        start = _day(self.config["start_date"])
        bookmark = self.get_bookmark(state, self.tap_stream_id, site, sub_type, None)
        if bookmark:
            start = max(start, _day(bookmark) - timedelta(days=self.lookback_days))
        if self.hourly:
            start = max(start, self.end_day() - timedelta(days=HOURLY_DAYS - 1))
        return start

    def write_bookmark(self, state: Dict, site: str, sub_type: str, value: str) -> None:
        """Writes bookmark to state file for a given stream, site, sub_type."""
        state.setdefault("bookmarks", {}).setdefault(self.tap_stream_id, {}).setdefault(site, {})[sub_type] = value
        write_state(state)

    def set_dimensions_in_payload(self, stream_metadata: Dict) -> List:
        """Set only the selected (field selection) dimensions in API
        payload."""
        selected_dimensions = []
        for dimension in self.dimension_list:
            if should_sync_field(
                metadata.get(stream_metadata, ("properties", dimension), "inclusion"),
                metadata.get(stream_metadata, ("properties", dimension), "selected"),
            ):
                selected_dimensions.append(dimension)
        return selected_dimensions

    def make_payload(self, sub_type: str, start_date: str, end_date: str, stream_metadata: Dict) -> Dict:
        """The query body (without paging) for one search type and window."""
        body = copy.deepcopy(self.body_params)
        if self.tap_stream_id == "performance_report_custom":
            body["dimensions"] = self.set_dimensions_in_payload(stream_metadata)
            # Requests for Discover cannot be grouped by device
            if sub_type == "discover" and "device" in body["dimensions"]:
                body["dimensions"].remove("device")
        if sub_type in {"discover", "googleNews"}:
            # Discover and Google News can't be aggregated by property, nor grouped by query.
            body["aggregationType"] = "auto"
            if "query" in body.get("dimensions", []):
                body["dimensions"].remove("query")
        return {
            "type": sub_type,
            "startDate": start_date,
            "endDate": end_date,
            "dataState": "hourly_all" if self.hourly else self.data_state,
            **body,
        }

    def query(self, site_url: str, body: Dict) -> Dict:
        """One searchAnalytics.query; a refused request logs a REQUEST FAILED line naming the
        property, stream, dates and rows, then fails the tap."""
        site_path = encode_and_format_url(site_url, self.path)
        try:
            return self.client.post(site_path, endpoint=self.tap_stream_id, data=json.dumps(body)) or {}
        except GoogleError as exc:
            log_request_failure(exc, self.tap_stream_id, site_url, body)
            raise

    def days_with_data(self, site_url: str, sub_type: str, start: date, end: date) -> Optional[set]:
        """The days of [start, end] with any impressions for this search type (one query by date
        per 30 days, shared by every report of the run), so a one-day-window report skips empty
        days. None when the report asks for windows of several days anyway."""
        if self.window_days > 1:
            return None
        key = (site_url, sub_type, self.data_state, start.isoformat(), end.isoformat())
        if key in _DAYS_WITH_DATA:
            return _DAYS_WITH_DATA[key]
        found = set()
        chunk_start = start
        while chunk_start <= end:
            chunk_end = min(chunk_start + timedelta(days=29), end)
            body = {
                "type": sub_type,
                "startDate": chunk_start.isoformat(),
                "endDate": chunk_end.isoformat(),
                "dataState": self.data_state,
                "dimensions": ["date"],
                "rowLimit": self.row_limit,
                "startRow": 0,
            }
            if sub_type in {"discover", "googleNews"}:
                body["aggregationType"] = "auto"
            for row in self.query(site_url, body).get("rows") or []:
                if row.get("keys") and (row.get("impressions") or row.get("clicks")):
                    found.add(row["keys"][0][:10])
            chunk_start = chunk_end + timedelta(days=1)
        _DAYS_WITH_DATA[key] = found
        return found

    def records_for(self, data: Dict, site_url: str, sub_type: str, dimensions: List[str]) -> List[Dict]:
        """The response's rows as records: dimensions from keys, the property, search type and
        whether each day's numbers are final (data_state)."""
        meta = data.get("metadata") or {}
        incomplete = (meta.get("firstIncompleteDate") or "")[:10]
        rows = transform_json(
            {self.data_key: data.get(self.data_key) or []},
            self.tap_stream_id,
            self.data_key,
            site_url,
            sub_type,
            dimensions_list=dimensions,
        )[self.data_key]
        first_fresh_hour = _instant(meta.get("firstIncompleteHour"))
        for row in rows:
            row.pop("metadata", None)
            if self.hourly:
                hour = str(row.get("hour") or "")
                row["date"] = hour[:10] or None
                at = _instant(hour)
                fresh = bool(first_fresh_hour and at and at >= first_fresh_hour)
            else:
                day = str(row.get("date") or "")[:10]
                fresh = bool(incomplete and day and day >= incomplete)
            row["data_state"] = "fresh" if fresh else "final"
        return rows

    def get_records_for_sub_type(
        self, site_url: str, sub_type: str, state: Dict, schema: Dict, stream_metadata: Dict
    ) -> None:
        """Every window from the start day to the end day; the bookmark moves to each window's
        last day once its rows are written."""
        start, end = self.start_day(state, site_url, sub_type), self.end_day()
        LOGGER.info(f"{self.tap_stream_id} {site_url} {sub_type}: {start} to {end}")
        if start > end:
            return
        with_data = self.days_with_data(site_url, sub_type, start, end)
        window_start = start
        while window_start <= end:
            window_end = min(window_start + timedelta(days=self.window_days - 1), end)
            first, last = window_start.isoformat(), window_end.isoformat()
            if with_data is None or first in with_data:
                payload = self.make_payload(sub_type, first, last, stream_metadata)
                offset = 0
                while True:
                    body = {**payload, "startRow": offset, "rowLimit": self.row_limit}
                    time_extracted = utils.now()
                    data = self.query(site_url, body)
                    records = self.records_for(data, site_url, sub_type, payload.get("dimensions", []))
                    self.validate_keys_in_data(records)
                    self.process_records(schema, stream_metadata, records, time_extracted)
                    if len(data.get(self.data_key) or []) < self.row_limit:
                        break
                    offset += self.row_limit
            self.write_bookmark(state, site_url, sub_type, last)
            window_start = window_end + timedelta(days=1)

    def validate_keys_in_data(self, extracted_data: List) -> None:
        """Validates the data by checking the primary keys in extracted
        data."""
        for record in extracted_data:
            for key in self.key_properties:
                if record.get(key) is None:
                    primary_keys_only = {id_field: record.get(id_field) for id_field in self.key_properties}
                    raise ValueError(f"Missing key {key} in record with primary keys {primary_keys_only}")

    def process_records(self, schema: Dict, stream_metadata: Dict, records: List, time_extracted: datetime) -> None:
        """Writes every record (the window's days are replaced downstream, so restated days
        arrive whole)."""
        with metrics.record_counter(self.tap_stream_id) as counter:
            for record in records:
                with Transformer() as transformer:
                    transformed_record = transformer.transform(record, schema, stream_metadata)
                write_record(self.tap_stream_id, transformed_record, time_extracted=time_extracted)
                counter.increment()
            self.records_extracted += counter.value

    def get_records_for_site(self, site_url: str, state: Dict, schema: Dict, stream_metadata: Dict) -> None:
        """Starts Syncing data for each sub_type for a given site Logs the
        total number of extracted records."""
        for sub_type in self.search_types():
            self.records_extracted = 0
            self.get_records_for_sub_type(site_url, sub_type, state, schema, stream_metadata)
            LOGGER.info(
                f"Total records extracted for Stream: {self.tap_stream_id}, Site: {site_url}, Type: {sub_type}:"
                f" {self.records_extracted}"
            )

    def get_records(self, state: Dict, schema: Dict, stream_metadata: Dict) -> None:
        """starts extracting data for each site_url configured by the user."""
        for site in self.get_site_url():
            LOGGER.info(f"Starting Sync for Stream {self.tap_stream_id}, Site {site}")
            self.get_records_for_site(site, state, schema, stream_metadata)
            LOGGER.info(f"Finished Sync for Stream {self.tap_stream_id}, Site {site}")

    def sync(self, state: Dict, schema: Dict, stream_metadata: Dict) -> None:
        """Starts Sync."""
        LOGGER.info(f"Starting Sync for Stream {self.tap_stream_id}")
        self.get_records(state, schema, stream_metadata)
        LOGGER.info(f"Finished Sync for Stream {self.tap_stream_id}")


class FullTableStream(BaseStream, ABC):
    """Base Class for Incremental Stream."""

    replication_method = "FULL_TABLE"
    forced_replication_method = "FULL_TABLE"
    api_method = "GET"
    valid_replication_keys = None
    replication_key = None

    @abstractmethod
    def get_records(self):
        """Extracts Records."""

    def sync(self, state: Dict, schema: Dict, stream_metadata: Dict):
        LOGGER.info("sync called from %s", self.__class__)
        with metrics.record_counter(self.tap_stream_id) as counter:
            time_extracted = utils.now()
            for record in self.get_records():
                with Transformer() as transformer:
                    transformed_record = transformer.transform(record, schema, stream_metadata)
                    write_record(self.tap_stream_id, transformed_record, time_extracted=time_extracted)
                    counter.increment()
