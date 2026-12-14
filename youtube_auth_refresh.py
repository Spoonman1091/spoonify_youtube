"""Refresh browser.json by reading the live YouTube session from Chrome.

The cookies are read from the user's own Chrome profile (decrypted via the
macOS Keychain "Chrome Safe Storage" item) and merged into the existing
ytmusicapi headers file. The file is only replaced once YouTube confirms the
session is logged in, so a failed refresh never clobbers working credentials.
"""

import json
import os
import tempfile
from typing import Any, Callable, Dict, Mapping

DEFAULT_CHROME_PROFILE = "Default"
CHROME_SUPPORT_DIR = "~/Library/Application Support/Google/Chrome"
COOKIE_DOMAIN = "youtube.com"
# At least one of each group must be present for a usable session.
REQUIRED_COOKIE_GROUPS = (("SID", "__Secure-3PSID"), ("SAPISID", "__Secure-3PAPISID"))
LIBRARY_BROWSE_ID = "FEmusic_liked_playlists"


class AuthRefreshError(Exception):
    """Raised when the YouTube session could not be refreshed."""


def build_cookie_header(cookies: Mapping[str, str]) -> str:
    """Format cookies as a single HTTP Cookie header value."""
    return "; ".join(f"{name}={value}" for name, value in cookies.items())


def with_cookie(headers: Mapping[str, str], cookie_header: str) -> Dict[str, str]:
    """Return a copy of headers with the Cookie header replaced."""
    kept = {k: v for k, v in headers.items() if k.lower() != "cookie"}
    return {**kept, "Cookie": cookie_header}


def extract_logged_in_flag(response: Mapping[str, Any]) -> bool:
    """Read the logged_in tracking flag from a YouTube Music API response."""
    params = response.get("responseContext", {}).get("serviceTrackingParams", [])
    for service in params:
        for param in service.get("params", []):
            if param.get("key") == "logged_in":
                return param.get("value") == "1"
    return False


def read_chrome_cookies(profile: str) -> Dict[str, str]:
    """Read and decrypt youtube.com cookies from a Chrome profile."""
    import browser_cookie3  # imported lazily: only needed for a real refresh

    cookie_file = os.path.join(os.path.expanduser(CHROME_SUPPORT_DIR), profile, "Cookies")
    if not os.path.exists(cookie_file):
        raise FileNotFoundError(f"Chrome cookie database not found: {cookie_file}")
    jar = browser_cookie3.chrome(cookie_file=cookie_file, domain_name=COOKIE_DOMAIN)
    return {cookie.name: cookie.value for cookie in jar}


def is_logged_in(headers: Mapping[str, str]) -> bool:
    """Ask YouTube Music whether these headers describe a logged-in session."""
    from ytmusicapi import YTMusic  # imported lazily to keep module import cheap

    client = YTMusic(json.dumps(dict(headers)))
    response = client._send_request("browse", {"browseId": LIBRARY_BROWSE_ID})
    return extract_logged_in_flag(response)


def _missing_session_cookies(cookies: Mapping[str, str]) -> list:
    return [group[0] for group in REQUIRED_COOKIE_GROUPS if not any(c in cookies for c in group)]


def _write_private_json(path: str, data: Mapping[str, str]) -> None:
    """Atomically write JSON to path with owner-only permissions."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".browser-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle, indent=2)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def refresh_browser_json(
    path: str,
    profile: str = DEFAULT_CHROME_PROFILE,
    read_cookies: Callable[[str], Mapping[str, str]] = read_chrome_cookies,
    check_login: Callable[[Mapping[str, str]], bool] = is_logged_in,
) -> int:
    """Refresh the Cookie header in an ytmusicapi browser.json from Chrome.

    Returns the number of cookies written. Raises AuthRefreshError on any
    failure, leaving the existing file untouched.
    """
    if not os.path.exists(path):
        raise AuthRefreshError(
            f"{path} not found. Run --setup-youtube or 'ytmusicapi browser' once first."
        )
    try:
        with open(path) as handle:
            current = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise AuthRefreshError(f"Could not read {path}: {exc}") from exc

    try:
        cookies = dict(read_cookies(profile))
    except Exception as exc:
        raise AuthRefreshError(
            f"Could not read cookies from Chrome profile '{profile}': {exc}"
        ) from exc

    missing = _missing_session_cookies(cookies)
    if missing:
        raise AuthRefreshError(
            f"Chrome profile '{profile}' has no YouTube session cookies "
            f"({', '.join(missing)} missing). Sign in to music.youtube.com in that profile."
        )

    updated = with_cookie(current, build_cookie_header(cookies))
    try:
        logged_in = check_login(updated)
    except Exception as exc:
        raise AuthRefreshError(f"Could not verify the refreshed session: {exc}") from exc
    if not logged_in:
        raise AuthRefreshError(
            f"YouTube reports the Chrome profile '{profile}' session is not logged in."
        )

    _write_private_json(path, updated)
    return len(cookies)
