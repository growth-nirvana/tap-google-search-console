from singer.logger import get_logger

from .abstract import IncrementalTableStream

LOGGER = get_logger()

# Search types a report grouped by query can be asked for (Discover and Google News have no
# queries), and by device (Discover can't be grouped by device).
WITHOUT_QUERY = ["web", "image", "video", "news"]
WITHOUT_DEVICE = ["web", "image", "video", "news", "googleNews"]


class PerformanceReportCustom(IncrementalTableStream):
    """Class Representing the `performance_report_custom` Stream."""

    tap_stream_id = "performance_report_custom"
    key_properties = ["site_url", "search_type", "date", "dimensions_hash_key"]
    valid_replication_keys = ("date",)
    window_days = 1

    body_params = {"aggregationType": "auto"}
    dimension_list = ["date", "country", "device", "page", "query"]


class PerformanceReportDate(IncrementalTableStream):
    """Class Representing the `performance_report_date` Stream."""

    tap_stream_id = "performance_report_date"
    key_properties = ["site_url", "search_type", "date"]
    valid_replication_keys = ("date",)

    body_params = {"aggregationType": "byProperty", "dimensions": ["date"]}


class PerformanceReportCountry(IncrementalTableStream):
    """Class Representing the `performance_report_country` Stream."""

    tap_stream_id = "performance_report_country"
    key_properties = ["site_url", "search_type", "date", "country"]
    valid_replication_keys = ("date",)

    body_params = {"aggregationType": "byProperty", "dimensions": ["date", "country"]}


class PerformanceReportDevices(IncrementalTableStream):
    """Class Representing the `performance_report_device` Stream."""

    tap_stream_id = "performance_report_device"
    key_properties = ["site_url", "search_type", "date", "device"]
    sub_types = WITHOUT_DEVICE
    valid_replication_keys = ("date",)

    body_params = {"aggregationType": "byProperty", "dimensions": ["date", "device"]}


class PerformanceReportCountryDevice(IncrementalTableStream):
    """`performance_report_country_device`: by date, country and device."""

    tap_stream_id = "performance_report_country_device"
    key_properties = ["site_url", "search_type", "date", "country", "device"]
    sub_types = WITHOUT_DEVICE
    valid_replication_keys = ("date",)

    body_params = {"aggregationType": "byProperty", "dimensions": ["date", "country", "device"]}


class PerformanceReportPage(IncrementalTableStream):
    """Class Representing the `performance_report_page` Stream."""

    tap_stream_id = "performance_report_page"
    key_properties = ["site_url", "search_type", "date", "page"]
    valid_replication_keys = ("date",)
    window_days = 1

    body_params = {"aggregationType": "byPage", "dimensions": ["date", "page"]}


class PerformanceReportQuery(IncrementalTableStream):
    """Class Representing the `performance_report_query` Stream."""

    tap_stream_id = "performance_report_query"
    key_properties = ["site_url", "search_type", "date", "query"]
    sub_types = WITHOUT_QUERY
    valid_replication_keys = ("date",)
    window_days = 1

    body_params = {"aggregationType": "byProperty", "dimensions": ["date", "query"]}


class PerformanceReportQueryPage(IncrementalTableStream):
    """`performance_report_query_page`: by date, query and page (Search Console's per-page
    numbers, so a query's pages sum to more than the query's own clicks and impressions)."""

    tap_stream_id = "performance_report_query_page"
    key_properties = ["site_url", "search_type", "date", "query", "page"]
    sub_types = WITHOUT_QUERY
    valid_replication_keys = ("date",)
    window_days = 1

    body_params = {"aggregationType": "byPage", "dimensions": ["date", "query", "page"]}


# --- Fivetran's report tables, by Fivetran's names (so SQL written against Fivetran's
# google_search_console schema reads these as they are). Each is by date (or hour), country and
# device, plus query and/or page; `_by_page` asks Search Console for its per-page numbers
# (aggregationType byPage), `_by_site` for its per-property numbers (byProperty). The hourly_*
# tables are the same reports by hour (dataState hourly_all), which Search Console keeps for
# about the last 10 days only.


class KeywordPageReport(IncrementalTableStream):
    """`keyword_page_report`: by date, country, device, page and query (byPage)."""

    tap_stream_id = "keyword_page_report"
    key_properties = ["site_url", "search_type", "date", "country", "device", "page", "query"]
    sub_types = WITHOUT_QUERY
    valid_replication_keys = ("date",)
    window_days = 1

    body_params = {"aggregationType": "byPage", "dimensions": ["date", "country", "device", "page", "query"]}


class KeywordSiteReportByPage(IncrementalTableStream):
    """`keyword_site_report_by_page`: by date, country, device and query (byPage)."""

    tap_stream_id = "keyword_site_report_by_page"
    key_properties = ["site_url", "search_type", "date", "country", "device", "query"]
    sub_types = WITHOUT_QUERY
    valid_replication_keys = ("date",)
    window_days = 1

    body_params = {"aggregationType": "byPage", "dimensions": ["date", "country", "device", "query"]}


class KeywordSiteReportBySite(IncrementalTableStream):
    """`keyword_site_report_by_site`: by date, country, device and query (byProperty)."""

    tap_stream_id = "keyword_site_report_by_site"
    key_properties = ["site_url", "search_type", "date", "country", "device", "query"]
    sub_types = WITHOUT_QUERY
    valid_replication_keys = ("date",)
    window_days = 1

    body_params = {"aggregationType": "byProperty", "dimensions": ["date", "country", "device", "query"]}


class PageReport(IncrementalTableStream):
    """`page_report`: by date, country, device and page (byPage)."""

    tap_stream_id = "page_report"
    key_properties = ["site_url", "search_type", "date", "country", "device", "page"]
    sub_types = WITHOUT_DEVICE
    valid_replication_keys = ("date",)
    window_days = 1

    body_params = {"aggregationType": "byPage", "dimensions": ["date", "country", "device", "page"]}


class SiteReportByPage(IncrementalTableStream):
    """`site_report_by_page`: by date, country and device (byPage)."""

    tap_stream_id = "site_report_by_page"
    key_properties = ["site_url", "search_type", "date", "country", "device"]
    sub_types = WITHOUT_DEVICE
    valid_replication_keys = ("date",)

    body_params = {"aggregationType": "byPage", "dimensions": ["date", "country", "device"]}


class SiteReportBySite(IncrementalTableStream):
    """`site_report_by_site`: by date, country and device (byProperty)."""

    tap_stream_id = "site_report_by_site"
    key_properties = ["site_url", "search_type", "date", "country", "device"]
    sub_types = WITHOUT_DEVICE
    valid_replication_keys = ("date",)

    body_params = {"aggregationType": "byProperty", "dimensions": ["date", "country", "device"]}


def _hourly(daily):
    """The hourly_* twin of a daily report: `hour` in place of `date` in the request, one day per
    request, dataState hourly_all; each row keeps `date` (the hour's day) for the loader."""
    dims = ["hour" if d == "date" else d for d in daily.body_params["dimensions"]]
    return type(
        "Hourly" + daily.__name__,
        (daily,),
        {
            "__doc__": f"`hourly_{daily.tap_stream_id}`: {daily.tap_stream_id} by hour (last ~10 days).",
            "tap_stream_id": "hourly_" + daily.tap_stream_id,
            "key_properties": [("hour" if k == "date" else k) for k in daily.key_properties],
            "hourly": True,
            "window_days": 1,
            "body_params": {**daily.body_params, "dimensions": dims},
        },
    )


FIVETRAN_DAILY = [
    KeywordPageReport,
    KeywordSiteReportByPage,
    KeywordSiteReportBySite,
    PageReport,
    SiteReportByPage,
    SiteReportBySite,
]
FIVETRAN_HOURLY = [_hourly(cls) for cls in FIVETRAN_DAILY]
