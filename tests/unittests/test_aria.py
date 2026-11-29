"""The aria branch: lookback re-pulls, day windows for query/page reports, paging, search types,
data_state, request failures naming the property."""

import json
import logging
from datetime import date

import pytest

from tap_google_search_console.discover import discover as discover_catalog
from tap_google_search_console.client import site_list
from tap_google_search_console.exceptions import GoogleForbiddenError
from tap_google_search_console.streams import STREAMS, abstract
from tap_google_search_console.streams.performance_reports import (
    PerformanceReportDate,
    PerformanceReportDevices,
    PerformanceReportQuery,
    PerformanceReportQueryPage,
)

SITE = "sc-domain:example.com"


class FakeClient:
    """Answers searchAnalytics.query from a function of the body; records every body."""

    def __init__(self, answer):
        self.answer = answer
        self.bodies = []

    def post(self, path, endpoint=None, data=None):
        body = json.loads(data)
        self.bodies.append((path, body))
        return self.answer(body)


@pytest.fixture(autouse=True)
def captured(monkeypatch):
    abstract._DAYS_WITH_DATA.clear()
    out = {"records": [], "states": []}
    monkeypatch.setattr(abstract, "write_record", lambda stream, record, time_extracted=None: out["records"].append((stream, record)))
    monkeypatch.setattr(abstract, "write_state", lambda state: out["states"].append(json.loads(json.dumps(state))))
    return out


def schema(stream):
    catalog = discover_catalog()
    entry = next(s for s in catalog.streams if s.tap_stream_id == stream)
    return entry.schema.to_dict(), {(): {"selected": True}}


def run(cls, config, answer, state=None):
    client = FakeClient(answer)
    stream = cls(client, {"site_urls": SITE, "start_date": "2026-01-01", **config})
    state = state if state is not None else {}
    stream.sync(state, *schema(cls.tap_stream_id))
    return client, state


def rows_by_date(body, extra=()):
    """One row per day of the window, with the dimensions asked for."""
    start, end = date.fromisoformat(body["startDate"]), date.fromisoformat(body["endDate"])
    out = []
    d = start
    while d <= end:
        keys = [d.isoformat(), *extra][: len(body["dimensions"])]
        out.append({"keys": keys, "clicks": 2.0, "impressions": 10.0, "ctr": 0.2, "position": 3.5})
        d = date.fromordinal(d.toordinal() + 1)
    return {"rows": out}


def test_site_urls_take_a_list_or_a_comma_string():
    assert site_list("sc-domain:a.com, https://b.com/ ,") == ["sc-domain:a.com", "https://b.com/"]
    assert site_list(["https://b.com/", "https://b.com/"]) == ["https://b.com/"]


def test_catalog_has_the_standard_reports_with_date_typed_and_data_state():
    names = {s.tap_stream_id for s in discover_catalog().streams}
    assert {
        "sites",
        "sitemaps",
        "performance_report_date",
        "performance_report_query",
        "performance_report_page",
        "performance_report_country_device",
        "performance_report_query_page",
    } <= names
    assert set(STREAMS) == names
    s, _ = schema("performance_report_query_page")
    assert s["properties"]["date"]["format"] == "date"
    assert "data_state" in s["properties"] and "search_type" in s["properties"]


def test_a_first_run_pulls_from_start_date_in_30_day_windows_for_every_search_type(captured):
    client, state = run(PerformanceReportDate, {"end_date": "2026-02-10", "search_types": ["web", "discover"]}, rows_by_date)
    web = [b for _, b in client.bodies if b["type"] == "web"]
    assert [(b["startDate"], b["endDate"]) for b in web] == [("2026-01-01", "2026-01-30"), ("2026-01-31", "2026-02-10")]
    assert all(b["dataState"] == "all" and b["rowLimit"] == 25000 and b["aggregationType"] == "byProperty" for b in web)
    discover_bodies = [b for _, b in client.bodies if b["type"] == "discover"]
    assert discover_bodies and all(b["aggregationType"] == "auto" for b in discover_bodies)
    assert state["bookmarks"]["performance_report_date"][SITE] == {"web": "2026-02-10", "discover": "2026-02-10"}
    assert len(captured["records"]) == 41 * 2
    stream, record = captured["records"][0]
    assert record["site_url"] == SITE and record["search_type"] == "web" and record["date"] == "2026-01-01"
    assert record["clicks"] == 2 and record["data_state"] == "final" and "keys" not in record


def test_a_later_run_pulls_the_lookback_again_and_writes_every_day_of_it(captured):
    state = {"bookmarks": {"performance_report_date": {SITE: {"web": "2026-03-10"}}}}
    client, state = run(PerformanceReportDate, {"end_date": "2026-03-12", "search_types": ["web"], "lookback_days": 5}, rows_by_date, state)
    assert [(b["startDate"], b["endDate"]) for _, b in client.bodies] == [("2026-03-05", "2026-03-12")]
    assert [r["date"] for _, r in captured["records"]] == [f"2026-03-{d:02d}" for d in range(5, 13)]
    assert state["bookmarks"]["performance_report_date"][SITE]["web"] == "2026-03-12"


def test_an_old_timestamp_bookmark_still_reads(captured):
    state = {"bookmarks": {"performance_report_date": {SITE: {"web": "2026-03-10T00:00:00.000000Z"}}}}
    client, _ = run(PerformanceReportDate, {"end_date": "2026-03-10", "search_types": ["web"], "lookback_days": 0}, rows_by_date, state)
    assert [(b["startDate"], b["endDate"]) for _, b in client.bodies] == [("2026-03-10", "2026-03-10")]


def test_fresh_days_say_so(captured):
    def answer(body):
        return {**rows_by_date(body), "metadata": {"firstIncompleteDate": "2026-01-03"}}

    run(PerformanceReportDate, {"end_date": "2026-01-04", "search_types": ["web"]}, answer)
    assert [(r["date"], r["data_state"]) for _, r in captured["records"]] == [
        ("2026-01-01", "final"),
        ("2026-01-02", "final"),
        ("2026-01-03", "fresh"),
        ("2026-01-04", "fresh"),
    ]


def test_query_reports_go_a_day_at_a_time_and_skip_days_without_impressions(captured):
    def answer(body):
        if body["dimensions"] == ["date"]:  # the days-with-data probe
            return {"rows": [{"keys": ["2026-01-02"], "clicks": 0, "impressions": 4}]}
        return {"rows": [{"keys": [body["startDate"], "aria"], "clicks": 1, "impressions": 4, "ctr": 0.25, "position": 1.0}]}

    client, state = run(PerformanceReportQuery, {"end_date": "2026-01-03", "search_types": ["web"]}, answer)
    report = [b for _, b in client.bodies if b["dimensions"] == ["date", "query"]]
    assert [(b["startDate"], b["endDate"]) for b in report] == [("2026-01-02", "2026-01-02")]
    assert [(r["date"], r["query"]) for _, r in captured["records"]] == [("2026-01-02", "aria")]
    assert state["bookmarks"]["performance_report_query"][SITE]["web"] == "2026-01-03"


def test_query_reports_never_ask_for_discover_or_google_news_and_device_never_for_discover():
    stream = PerformanceReportQueryPage(None, {"site_urls": SITE, "start_date": "2026-01-01"})
    assert stream.search_types() == ["web", "image", "video", "news"]
    assert PerformanceReportDevices(None, {"site_urls": SITE, "start_date": "2026-01-01"}).search_types() == [
        "web", "image", "video", "news", "googleNews"
    ]
    with pytest.raises(ValueError):
        PerformanceReportDate(None, {"search_types": ["shopping"]}).search_types()


def test_a_full_page_asks_for_the_next(captured):
    pages = {0: 25000, 25000: 3}

    def answer(body):
        if body["dimensions"] == ["date"]:
            return {"rows": [{"keys": [body["startDate"]], "impressions": 1}]}
        n = pages[body["startRow"]]
        return {"rows": [{"keys": [body["startDate"], f"q{body['startRow'] + i}", "/p"], "clicks": 0, "impressions": 1} for i in range(n)]}

    client, _ = run(PerformanceReportQueryPage, {"end_date": "2026-01-01", "search_types": ["web"]}, answer)
    report = [b for _, b in client.bodies if len(b["dimensions"]) == 3]
    assert [b["startRow"] for b in report] == [0, 25000]
    assert report[0]["aggregationType"] == "byPage"
    assert len(captured["records"]) == 25003


def test_a_refused_request_names_the_property(caplog):
    def answer(body):
        raise GoogleForbiddenError("HTTP-error-code: 403, Error: User does not have sufficient permission for site")

    with caplog.at_level(logging.ERROR), pytest.raises(GoogleForbiddenError):
        run(PerformanceReportDate, {"end_date": "2026-01-02", "search_types": ["web"]}, answer)
    line = next(r.getMessage() for r in caplog.records if "REQUEST FAILED" in r.getMessage())
    detail = json.loads(line.split("REQUEST FAILED ", 1)[1])
    assert detail["account_id"] == SITE and detail["status"] == 403 and detail["stream"] == "performance_report_date"
    assert detail["cause"] == "permission_denied" and detail["start_date"] == "2026-01-01"


def test_start_after_end_pulls_nothing(captured):
    client, _ = run(PerformanceReportDate, {"start_date": "2026-05-01", "end_date": "2026-04-01", "search_types": ["web"]}, rows_by_date)
    assert client.bodies == [] and captured["records"] == []
