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
