"""Fivetran's report tables by Fivetran's names: each asks Search Console for its dimensions and
aggregation, keys its rows on them, and the hourly ones ask by hour for the last 10 days."""

from datetime import date

import pytest

from tap_google_search_console.streams import STREAMS
from tap_google_search_console.streams.performance_reports import FIVETRAN_DAILY, FIVETRAN_HOURLY

from test_aria import SITE, captured, rows_by_date, run, schema  # noqa: F401  (fixture)

EXPECTED = {
    "keyword_page_report": ("byPage", ["date", "country", "device", "page", "query"]),
    "keyword_site_report_by_page": ("byPage", ["date", "country", "device", "query"]),
    "keyword_site_report_by_site": ("byProperty", ["date", "country", "device", "query"]),
    "page_report": ("byPage", ["date", "country", "device", "page"]),
    "site_report_by_page": ("byPage", ["date", "country", "device"]),
    "site_report_by_site": ("byProperty", ["date", "country", "device"]),
}


def keyed(body):
    """One row per request: the window's first day (or its 3 am hour) and a value per dimension;
    the days-with-data probe finds every day."""
    if body["dimensions"] == ["date"]:
        return rows_by_date(body)
    keys = []
    for dim in body["dimensions"]:
        if dim == "date":
            keys.append(body["startDate"])
        elif dim == "hour":
            keys.append(body["startDate"] + "T03:00:00-08:00")
        else:
            keys.append(dim + "-x")
    return {"rows": [{"keys": keys, "clicks": 3, "impressions": 30, "ctr": 0.1, "position": 2.0}]}


def test_the_twelve_fivetran_tables_are_in_the_catalog():
    names = set(EXPECTED) | {"hourly_" + n for n in EXPECTED}
    assert names <= set(STREAMS)
    assert {c.tap_stream_id for c in FIVETRAN_DAILY + FIVETRAN_HOURLY} == names
    s, _ = schema("hourly_keyword_page_report")
    assert s["properties"]["hour"]["format"] == "date-time" and s["properties"]["date"]["format"] == "date"


@pytest.mark.parametrize("cls", FIVETRAN_DAILY, ids=lambda c: c.tap_stream_id)
def test_daily_reports_ask_for_fivetrans_dimensions_and_key_on_them(cls, captured):
    aggregation, dims = EXPECTED[cls.tap_stream_id]
    client, _ = run(cls, {"start_date": "2026-03-01", "end_date": "2026-03-02", "search_types": ["web"]}, keyed)
    asked = [b for _, b in client.bodies if b["dimensions"] != ["date"]]
    assert asked and all(b["aggregationType"] == aggregation and b["dimensions"] == dims and b["dataState"] == "all" for b in asked)
    record = captured["records"][0][1]
    for key in cls.key_properties:
        assert record[key] is not None
    assert record["site_url"] == SITE and record["data_state"] == "final"


def test_query_tables_never_ask_discover_or_google_news(captured):
    cls = STREAMS["keyword_page_report"]
    client, _ = run(cls, {"start_date": "2026-03-01", "end_date": "2026-03-01"}, keyed)
    assert {b["type"] for _, b in client.bodies} == {"web", "image", "video", "news"}


@pytest.mark.parametrize("cls", FIVETRAN_HOURLY, ids=lambda c: c.tap_stream_id)
def test_hourly_reports_ask_by_hour_with_hourly_all_and_carry_the_day(cls, captured):
    client, state = run(cls, {"start_date": "2026-03-10", "end_date": "2026-03-10", "search_types": ["web"]}, keyed)
    asked = [b for _, b in client.bodies if b["dimensions"] != ["date"]]
    assert asked and all(b["dataState"] == "hourly_all" and b["dimensions"][0] == "hour" for b in asked)
    record = captured["records"][0][1]
    assert record["date"] == "2026-03-10"
    assert record["hour"].startswith("2026-03-10")
    assert state["bookmarks"][cls.tap_stream_id][SITE]["web"] == "2026-03-10"


def test_hourly_reports_reach_back_10_days_only(captured):
    cls = STREAMS["hourly_site_report_by_site"]
    client, _ = run(cls, {"start_date": "2026-01-01", "end_date": "2026-03-20", "search_types": ["web"]}, keyed)
    days = sorted({b["startDate"] for _, b in client.bodies if b["dimensions"] != ["date"]})
    assert days[0] == "2026-03-11" and days[-1] == "2026-03-20" and len(days) == 10


def test_fresh_hours_say_so(captured):
    cls = STREAMS["hourly_site_report_by_site"]

    def answer(body):
        if body["dimensions"] == ["date"]:
            return {"rows": [{"keys": [body["startDate"]], "clicks": 1, "impressions": 1}]}
        return {
            "rows": [
                {"keys": [body["startDate"] + "T01:00:00-08:00", "usa", "MOBILE"], "clicks": 1, "impressions": 2},
                {"keys": [body["startDate"] + "T05:00:00-08:00", "usa", "MOBILE"], "clicks": 1, "impressions": 2},
            ],
            "metadata": {"firstIncompleteHour": body["startDate"] + "T04:00:00-08:00"},
        }

    run(cls, {"start_date": "2026-03-10", "end_date": "2026-03-10", "search_types": ["web"]}, answer)
    assert [r["data_state"] for _, r in captured["records"]] == ["final", "fresh"]
