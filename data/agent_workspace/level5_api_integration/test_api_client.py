import json
import httpx
import pytest

from api_client import APIClient
from api_registry import PUBLIC_TEST_SERVICES
from api_validator import classify_http_error, validate_json_keys


def test_invalid_url_and_missing_credentials() -> None:
    c = APIClient()
    assert c.request("ftp://bad-scheme")["error_type"] == "invalid_url"
    assert c.request("https://api.example.com/secure", requires_auth=True, auth_env_var="UNSET_KEY_XYZ")["error_type"] == "missing_credentials"


def test_validator_and_error_classification() -> None:
    ok, errs = validate_json_keys({"id": 1, "title": "x"}, ["id", "title"])
    assert ok is True and errs == []
    assert validate_json_keys({"id": 1}, ["id", "title"])[0] is False
    assert classify_http_error(429) == "rate_limit"
    assert classify_http_error(404) == "not_found"
    assert classify_http_error(503) == "server_error"


def test_mocked_timeout_and_invalid_json(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_timeout(self, url, **kw):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(httpx.Client, "get", raise_timeout)
    c = APIClient(max_retries=0)
    assert c.request("https://example.com")["error_type"] == "timeout"

    class FakeResp:
        status_code = 200
        def json(self):
            raise json.JSONDecodeError("bad", "{", 0)

    monkeypatch.setattr(httpx.Client, "get", lambda self, url, **kw: FakeResp())
    assert c.request("https://example.com")["error_type"] == "invalid_json"


def test_live_public_apis_smoke() -> None:
    c = APIClient(timeout_seconds=12.0, max_retries=1)
    r_get = c.request(PUBLIC_TEST_SERVICES["jsonplaceholder_get"].base_url)
    assert r_get["ok"] is True and r_get["status_code"] == 200
    assert r_get["data"]["id"] == 1

    r_post = c.request(
        PUBLIC_TEST_SERVICES["jsonplaceholder_post"].base_url,
        method="POST",
        json_body={"title": "superweb_test", "body": "ping", "userId": 1},
    )
    assert r_post["ok"] is True and r_post["status_code"] in (200, 201)

    r_404 = c.request("https://jsonplaceholder.typicode.com/todos/999999999")
    assert r_404["ok"] is False and r_404["error_type"] == "not_found"

    r_weather = c.request(PUBLIC_TEST_SERVICES["open_meteo"].base_url)
    assert r_weather["ok"] is True and "current_weather" in r_weather["data"]

    r_country = c.request(PUBLIC_TEST_SERVICES["rest_countries"].base_url)
    # REST Countries returns either 200 JSON list or 301 redirect (recorded honestly without blind follow).
    assert (r_country["ok"] is True and isinstance(r_country["data"], list)) or (
        r_country["status_code"] in (301, 302, 307, 308) and r_country["error_type"] == "redirect"
    )
