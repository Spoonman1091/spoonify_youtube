import json
import os
import stat
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import youtube_auth_refresh as refresh  # noqa: E402

GOOD_COOKIES = {
    "SID": "sid-value",
    "SAPISID": "sapisid-value",
    "__Secure-1PSIDTS": "ts-value",
}
OLD_HEADERS = {
    "User-Agent": "UA",
    "Authorization": "SAPISIDHASH old",
    "Cookie": "SID=stale",
    "X-Goog-AuthUser": "0",
}


@pytest.fixture
def auth_file(tmp_path):
    path = tmp_path / "browser.json"
    path.write_text(json.dumps(OLD_HEADERS))
    return str(path)


def test_build_cookie_header_joins_pairs():
    assert refresh.build_cookie_header({"a": "1", "b": "2"}) == "a=1; b=2"


def test_with_cookie_returns_new_dict_and_preserves_other_headers():
    result = refresh.with_cookie(OLD_HEADERS, "SID=new")
    assert result["Cookie"] == "SID=new"
    assert result["User-Agent"] == "UA"
    assert OLD_HEADERS["Cookie"] == "SID=stale"  # input not mutated


def test_with_cookie_replaces_differently_cased_cookie_key():
    result = refresh.with_cookie({"cookie": "old", "X": "y"}, "new")
    assert [k for k in result if k.lower() == "cookie"] == ["Cookie"]
    assert result["Cookie"] == "new"


def test_refresh_writes_file_when_logged_in(auth_file):
    count = refresh.refresh_browser_json(
        auth_file,
        read_cookies=lambda profile: GOOD_COOKIES,
        check_login=lambda headers: True,
    )
    written = json.load(open(auth_file))
    assert written["Cookie"] == "SID=sid-value; SAPISID=sapisid-value; __Secure-1PSIDTS=ts-value"
    assert written["User-Agent"] == "UA"
    assert count == 3
    assert stat.S_IMODE(os.stat(auth_file).st_mode) == 0o600


def test_refresh_leaves_file_untouched_when_not_logged_in(auth_file):
    with pytest.raises(refresh.AuthRefreshError, match="not logged in"):
        refresh.refresh_browser_json(
            auth_file,
            read_cookies=lambda profile: GOOD_COOKIES,
            check_login=lambda headers: False,
        )
    assert json.load(open(auth_file)) == OLD_HEADERS


def test_refresh_rejects_cookies_missing_session_values(auth_file):
    with pytest.raises(refresh.AuthRefreshError, match="SID"):
        refresh.refresh_browser_json(
            auth_file,
            read_cookies=lambda profile: {"PREF": "x"},
            check_login=lambda headers: True,
        )
    assert json.load(open(auth_file)) == OLD_HEADERS


def test_refresh_wraps_cookie_read_failure(auth_file):
    def boom(profile):
        raise OSError("keychain denied")

    with pytest.raises(refresh.AuthRefreshError, match="keychain denied"):
        refresh.refresh_browser_json(
            auth_file, read_cookies=boom, check_login=lambda headers: True
        )


def test_refresh_errors_when_auth_file_missing(tmp_path):
    with pytest.raises(refresh.AuthRefreshError, match="not found"):
        refresh.refresh_browser_json(
            str(tmp_path / "nope.json"),
            read_cookies=lambda profile: GOOD_COOKIES,
            check_login=lambda headers: True,
        )


def test_refresh_passes_profile_to_reader(auth_file):
    seen = []

    def reader(profile):
        seen.append(profile)
        return GOOD_COOKIES

    refresh.refresh_browser_json(
        auth_file, profile="Profile 2", read_cookies=reader, check_login=lambda h: True
    )
    assert seen == ["Profile 2"]


def test_extract_logged_in_flag_reads_tracking_params():
    response = {
        "responseContext": {
            "serviceTrackingParams": [
                {"service": "CSI", "params": [{"key": "c", "value": "WEB_REMIX"}]},
                {"service": "GFEEDBACK", "params": [{"key": "logged_in", "value": "1"}]},
            ]
        }
    }
    assert refresh.extract_logged_in_flag(response) is True
    response["responseContext"]["serviceTrackingParams"][1]["params"][0]["value"] = "0"
    assert refresh.extract_logged_in_flag(response) is False
    assert refresh.extract_logged_in_flag({}) is False


def test_refresh_errors_on_malformed_auth_file(tmp_path):
    path = tmp_path / "browser.json"
    path.write_text("{not json")
    with pytest.raises(refresh.AuthRefreshError, match="Could not read"):
        refresh.refresh_browser_json(
            str(path), read_cookies=lambda p: GOOD_COOKIES, check_login=lambda h: True
        )


def test_refresh_wraps_login_check_failure(auth_file):
    def boom(headers):
        raise RuntimeError("network down")

    with pytest.raises(refresh.AuthRefreshError, match="network down"):
        refresh.refresh_browser_json(
            auth_file, read_cookies=lambda p: GOOD_COOKIES, check_login=boom
        )
    assert json.load(open(auth_file)) == OLD_HEADERS


def test_failed_write_leaves_no_temp_file(auth_file, monkeypatch):
    monkeypatch.setattr(refresh.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        refresh.refresh_browser_json(
            auth_file, read_cookies=lambda p: GOOD_COOKIES, check_login=lambda h: True
        )
    leftovers = [f for f in os.listdir(os.path.dirname(auth_file)) if f.endswith(".tmp")]
    assert leftovers == []
