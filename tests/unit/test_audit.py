"""Audit queries paginate read-only POSTs through the shared transport."""

import json
from unittest.mock import Mock

import pytest
import requests

from addepy import AddePy, ForbiddenError, ValidationError
from addepy.exceptions import ProtocolError


AUDIT_URL = "https://example.addepar.com/api/v1/audit_trail"
NEXT_PAGE = "/v1/audit_trail?page[number]=1&page[size]=500"


def response(document, status=200, headers=None):
    result = requests.Response()
    result.status_code = status
    result.headers.update(headers or {})
    result._content = json.dumps(document).encode()
    result._content_consumed = True
    return result


def page(*entry_ids, next_link=None):
    return response(
        {
            "data": [{"id": entry_id, "type": "audit_trail"} for entry_id in entry_ids],
            "links": {"prev": None, "next": next_link},
        }
    )


def client_with(*replies, token_provider=None):
    session = Mock(spec=requests.Session)
    session.request.side_effect = replies
    auth = (
        {"token_provider": token_provider}
        if token_provider is not None
        else {"api_key": "encoded"}
    )
    return AddePy("example", "1", session=session, **auth), session


@pytest.mark.parametrize(
    "method,object_type",
    [
        ("query_login_attempts", "login_attempt"),
        ("query_attribute_changes", "attribute"),
        ("query_transaction_changes", "transaction"),
        ("query_permission_changes", "permission"),
    ],
)
def test_named_queries_repost_body_and_map_page_limit(method, object_type):
    client, session = client_with(page("first", next_link=NEXT_PAGE), page("second"))
    filters = {"user_type": "custom", "users": ["17"], "actions": ["Add"]}
    result = getattr(client.admin.audit, method)(
        "2026-10-27", "2026-10-28", page_limit=1, window_days=2, **filters
    )
    assert [entry["id"] for entry in result] == ["first", "second"]
    assert session.request.call_count == 2
    for number, call in enumerate(session.request.call_args_list):
        assert call.args == ("POST", AUDIT_URL)
        assert call.kwargs["json"] == {
            "data": {
                "type": "audit_trail",
                "attributes": {
                    "object_type": object_type,
                    "start_date": "2026-10-27",
                    "end_date": "2026-10-28",
                    **filters,
                },
            }
        }
        assert call.kwargs["params"] == {"page[number]": number, "page[size]": 1}
        assert call.kwargs["headers"]["Accept"] == "application/vnd.api+json"
        assert call.kwargs["headers"]["Authorization"] == "Basic encoded"
        assert call.kwargs["headers"]["Addepar-Firm"] == "1"
        assert call.kwargs["timeout"] == (10, 60)


@pytest.mark.parametrize(
    "next_link",
    [
        "https://other.example/not-the-resource?page[number]=13&page[size]=7",
        {"href": "?page[number]=15&page[size]=19"},
    ],
)
def test_next_link_only_signals_another_post_to_the_configured_route(next_link):
    client, session = client_with(page("first", next_link=next_link), page("second"))
    result = client.admin.audit.query_audit_logs("position", page_size=60000)
    assert [entry["id"] for entry in result] == ["first", "second"]
    assert session.request.call_args.args == ("POST", AUDIT_URL)
    assert session.request.call_args.kwargs["params"] == {
        "page[number]": 1,
        "page[size]": 60000,
    }


def test_audit_repeated_next_link_raises_before_another_request():
    client, session = client_with(
        page("first", next_link=NEXT_PAGE), page("second", next_link=NEXT_PAGE)
    )
    with pytest.raises(ProtocolError):
        client.admin.audit.query_audit_logs("position")
    assert session.request.call_count == 2


def test_iterator_fetches_new_pages_and_daily_windows_only_on_demand():
    client, session = client_with(
        page("a", "b", next_link=NEXT_PAGE),
        page("c"),
        page("d", next_link=NEXT_PAGE),
        page("e"),
    )
    entries = client.admin.audit.iter_audit_logs("position", "2024-02-29", "2024-03-01")
    assert iter(entries) is entries
    session.request.assert_not_called()
    for entry_id, expected_requests in [
        ("a", 1),
        ("b", 1),
        ("c", 2),
        ("d", 3),
        ("e", 4),
    ]:
        assert next(entries)["id"] == entry_id
        assert session.request.call_count == expected_requests
    assert list(entries) == []
    assert [
        (call.kwargs["json"]["data"]["attributes"], call.kwargs["params"])
        for call in session.request.call_args_list
    ] == [
        (
            {"object_type": "position", "start_date": day, "end_date": day},
            {"page[number]": number, "page[size]": 5000},
        )
        for day in ["2024-02-29", "2024-03-01"]
        for number in [0, 1]
    ]


def test_duplicate_ids_appear_once_across_pages_and_windows_with_one_warning():
    first = {"id": "a", "type": "audit_trail", "attributes": {"source": "Manual"}}
    replies = [
        response(
            {
                "data": [first, {"id": "b", "type": "audit_trail"}],
                "links": {"next": NEXT_PAGE},
            }
        ),
        page("b", "c"),
        page("a", "c", "d"),
    ]
    client, _ = client_with(*replies, *replies)
    for _ in range(2):
        with pytest.warns(RuntimeWarning) as warnings:
            entries = client.admin.audit.query_audit_logs(
                "position", "2026-10-27", "2026-10-28"
            )
        assert len(warnings) == 1
        assert [entry["id"] for entry in entries] == ["a", "b", "c", "d"]
        assert entries[0] == first


def test_audit_next_page_uses_current_token():
    provider = Mock(side_effect=["first-token", "second-token"])
    client, session = client_with(
        page("first", next_link=NEXT_PAGE), page("second"), token_provider=provider
    )
    client.admin.audit.query_attribute_changes("2026-10-27", "2026-10-27")
    assert [
        call.kwargs["headers"]["Authorization"]
        for call in session.request.call_args_list
    ] == ["Bearer first-token", "Bearer second-token"]


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize("failed_page", [0, 1])
def test_audit_retries_the_same_read_only_post(status, failed_page, monkeypatch):
    sleep = Mock()
    monkeypatch.setattr("addepy.transport.time.sleep", sleep)
    replies = [page("first", next_link=NEXT_PAGE), page("second")]
    replies.insert(failed_page, response({"errors": []}, status, {"Retry-After": "2"}))
    client, session = client_with(*replies)
    result = client.admin.audit.query_attribute_changes("2026-10-27", "2026-10-27")
    assert [entry["id"] for entry in result] == ["first", "second"]
    assert session.request.call_count == 3
    calls = session.request.call_args_list
    assert calls[failed_page].args == calls[failed_page + 1].args == ("POST", AUDIT_URL)
    assert (
        calls[failed_page].kwargs["params"] == calls[failed_page + 1].kwargs["params"]
    )
    assert calls[failed_page].kwargs["json"] == calls[failed_page + 1].kwargs["json"]
    sleep.assert_called_once_with(2)


def test_audit_next_page_raises_sdk_error_with_response_details():
    denied = response(
        {"errors": [{"detail": "Permission denied"}]},
        403,
        {"X-Request-ID": "audit-request"},
    )
    client, session = client_with(page("first", next_link=NEXT_PAGE), denied)
    with pytest.raises(ForbiddenError) as caught:
        client.admin.audit.query_attribute_changes("2026-10-27", "2026-10-27")
    assert caught.value.response is denied
    assert caught.value.status_code == 403
    assert caught.value.request_id == "audit-request"
    assert session.request.call_count == 2


def test_unknown_object_type_is_forwarded_for_server_validation():
    document = {"errors": [{"detail": "Invalid object type: future_type"}]}
    client, session = client_with(response(document, 400))
    with pytest.raises(ValidationError) as caught:
        client.admin.audit.query_audit_logs("future_type")
    assert caught.value.errors == document["errors"]
    assert (
        session.request.call_args.kwargs["json"]["data"]["attributes"]["object_type"]
        == "future_type"
    )


@pytest.mark.parametrize("first_page", [True, False])
def test_audit_rejects_malformed_collection_on_any_page(first_page):
    replies = [] if first_page else [page("first", next_link=NEXT_PAGE)]
    client, _ = client_with(*replies, response({"data": {"id": "not-an-array"}}))
    with pytest.raises(ProtocolError):
        client.admin.audit.query_attribute_changes("2026-10-27", "2026-10-27")
