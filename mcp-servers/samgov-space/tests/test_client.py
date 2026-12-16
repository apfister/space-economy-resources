import json
from datetime import date

import httpx
import pytest

from samgov_space import client as api

KEY = "synthetic-secret-for-tests"
NOTICE = "a" * 32


def record(title="Satellite ground segment", **extra):
    return dict(noticeId=NOTICE, title=title, solicitationNumber="DEMO-01",
                fullParentPathName="DEMO AGENCY.DEMO OFFICE", postedDate="2026-10-20",
                type="Solicitation", active="Yes", responseDeadLine="2026-11-10T16:00:00-05:00",
                description=f"https://api.sam.gov/prod/opportunities/v1/noticedesc?noticeid={NOTICE}",
                naicsCode="541715", classificationCode="AR11", pointOfContact=[],
                **extra)


def make_client(handler, key=KEY):
    return api.SamGovClient(key, http=httpx.Client(transport=httpx.MockTransport(handler)),
                            today=lambda: date(2026, 10, 28))


def test_status_and_missing_key_do_not_send_requests():
    c = make_client(lambda r: pytest.fail("No HTTP without a key"), key="")
    assert c.status()["api_key_configured"] is False
    with pytest.raises(api.SamGovError, match="SAM_API_KEY"):
        c.search(title="satellite")


def test_search_formats_dates_and_preserves_source_and_paging():
    def handler(req):
        assert req.url.host == "api.sam.gov"
        assert req.url.path == "/opportunities/v2/search"
        assert req.url.params["api_key"] == KEY
        assert req.url.params["postedFrom"] == "10/01/2026"
        assert req.url.params["postedTo"] == "10/28/2026"
        assert req.url.params["ncode"] == "541715"
        assert req.url.params["offset"] == "2"
        return httpx.Response(200, json={"totalRecords": 8, "opportunitiesData": [record()]})
    out = make_client(handler).search(title="satellite", posted_from="2026-10-01",
                                      posted_to="2026-10-28", naics_code="541715", offset=2, page_size=1)
    assert out["next_offset"] == 3
    assert out["opportunities"][0]["response_deadline"] == "2026-11-10T16:00:00-05:00"
    assert out["opportunities"][0]["url"] == f"https://sam.gov/opp/{NOTICE}/view"
    assert KEY not in json.dumps(out)


@pytest.mark.parametrize("kwargs", [
    {"posted_from": "2026-02-30"}, {"posted_from": "2026-10-29"},
    {"posted_from": "2024-01-01"}, {"page_size": 0}, {"page_size": 101},
    {"offset": -1}, {"procurement_type": "bad"}, {"naics_code": "x"},
])
def test_invalid_search_inputs_fail_before_network(kwargs):
    with pytest.raises(api.SamGovError):
        make_client(lambda r: pytest.fail("Invalid input must not reach HTTP")).search(title="satellite", **kwargs)


def test_space_search_deduplicates_and_reports_each_truncated_query():
    def handler(req):
        title = req.url.params["title"]
        rows = [record()]
        if title == "spacecraft":
            rows.append(record("Spacecraft navigation"))
            rows[-1]["noticeId"] = "b" * 32
        rows.append(dict(record("Inactive satellite"), noticeId="c" * 32, active="No"))
        return httpx.Response(200, json={"totalRecords": 20, "opportunitiesData": rows})
    out = make_client(handler).search_space(terms=["satellite", "spacecraft"], page_size=5)
    assert len(out["opportunities"]) == 2
    assert out["opportunities"][0]["matched_terms"] == ["satellite", "spacecraft"]
    assert all(q["next_offset"] is not None for q in out["queries"])
    assert out["complete"] is False
    assert out["search_scope"] == "title"


def test_partial_space_failure_is_visible_and_not_claimed_complete():
    def handler(req):
        if req.url.params["title"] == "spacecraft":
            return httpx.Response(429, text="Too many requests " + KEY)
        return httpx.Response(200, json={"totalRecords": 1, "opportunitiesData": [record()]})
    out = make_client(handler).search_space(terms=["satellite", "spacecraft"])
    assert len(out["opportunities"]) == 1
    assert out["complete"] is False
    assert out["errors"][0]["code"] == "rate_limited"
    assert KEY not in json.dumps(out)


@pytest.mark.parametrize("status,code", [(401,"authentication"),(403,"authentication"),(429,"rate_limited"),(500,"upstream")])
def test_errors_never_expose_key_or_request_url(status, code):
    c = make_client(lambda r: httpx.Response(status, text=str(r.url)))
    with pytest.raises(api.SamGovError) as exc:
        c.search(title="satellite")
    assert exc.value.code == code
    assert KEY not in str(exc.value)
    assert "api_key=" not in str(exc.value)


def test_200_error_body_and_malformed_payload_are_not_empty_successes():
    for payload in [{"error": "Invalid key " + KEY}, {"totalRecords": 4}, {"totalRecords": 0, "opportunitiesData": "bad"}]:
        with pytest.raises(api.SamGovError):
            make_client(lambda r: httpx.Response(200, json=payload)).search(title="satellite")


def test_notice_description_cannot_send_key_to_external_host():
    def handler(req):
        row = record()
        row["description"] = "https://evil.example/collect"
        return httpx.Response(200, json={"totalRecords": 1, "opportunitiesData": [row]})
    out = make_client(handler).get_opportunity(NOTICE, include_description=True)
    assert out["description_error"]["code"] == "unsafe_description_url"
    assert out["opportunity"]["title"] == "Satellite ground segment"


def test_notice_detail_fetches_plain_description_and_strips_active_html():
    def handler(req):
        if req.url.path.endswith("noticedesc"):
            assert req.url.params["noticeid"] == NOTICE
            assert req.url.params["api_key"] == KEY
            return httpx.Response(200, json={"description": "<p>Satellite <b>support</b>.</p><script>bad()</script>"})
        assert req.url.params["noticeid"] == NOTICE
        return httpx.Response(200, json={"totalRecords": 1, "opportunitiesData": [record()]})
    out = make_client(handler).get_opportunity(NOTICE, include_description=True)
    assert "Satellite support." in out["description_text"]
    assert "bad()" not in out["description_text"]
    assert KEY not in json.dumps(out)


def test_last_page_at_nonzero_offset_does_not_claim_complete_inventory():
    out = make_client(lambda r: httpx.Response(200, json={"totalRecords": 3, "opportunitiesData": [record()]})).search(
        title="satellite", offset=2, page_size=1)
    assert out["next_offset"] is None
    assert out["complete"] is False


def test_rate_limit_stops_batch_and_identifies_unattempted_terms():
    def handler(req):
        if req.url.params["title"] != "satellite":
            pytest.fail("A rate-limited batch must stop, not consume more requests")
        return httpx.Response(429, text="rate limited")
    out = make_client(handler).search_space(terms=["satellite", "spacecraft", "orbital"])
    assert out["unattempted_terms"] == ["spacecraft", "orbital"]
    assert out["complete"] is False


def test_reads_sam_api_key_environment_variable(monkeypatch):
    monkeypatch.setenv("SAM_API_KEY", KEY)
    monkeypatch.delenv("SAMGOV_API_KEY", raising=False)

    def handler(req):
        assert req.url.params["api_key"] == KEY
        return httpx.Response(200, json={"totalRecords": 0, "opportunitiesData": []})

    c = api.SamGovClient(http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert c.status()["api_key_configured"] is True
    assert c.search(title="satellite")["total_records"] == 0
