from .performance_reports import (
    FIVETRAN_DAILY,
    FIVETRAN_HOURLY,
    PerformanceReportCountry,
    PerformanceReportCountryDevice,
    PerformanceReportCustom,
    PerformanceReportDate,
    PerformanceReportDevices,
    PerformanceReportPage,
    PerformanceReportQuery,
    PerformanceReportQueryPage,
)
from .sitemaps import Sitemaps
from .sites import Sites

STREAMS = {
    Sites.tap_stream_id: Sites,
    Sitemaps.tap_stream_id: Sitemaps,
    PerformanceReportCustom.tap_stream_id: PerformanceReportCustom,
    PerformanceReportDate.tap_stream_id: PerformanceReportDate,
    PerformanceReportCountry.tap_stream_id: PerformanceReportCountry,
    PerformanceReportDevices.tap_stream_id: PerformanceReportDevices,
    PerformanceReportCountryDevice.tap_stream_id: PerformanceReportCountryDevice,
    PerformanceReportPage.tap_stream_id: PerformanceReportPage,
    PerformanceReportQuery.tap_stream_id: PerformanceReportQuery,
    PerformanceReportQueryPage.tap_stream_id: PerformanceReportQueryPage,
    **{cls.tap_stream_id: cls for cls in FIVETRAN_DAILY + FIVETRAN_HOURLY},
}
