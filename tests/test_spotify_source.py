import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import spotify_to_youtube as s2y  # noqa: E402


@pytest.mark.parametrize("cli, config, expected", [
    (None, None, "auto"),
    (None, "web", "web"),
    (None, " WEB ", "web"),
    ("api", "web", "api"),
    ("web", None, "web"),
])
def test_resolve_spotify_source(cli, config, expected):
    assert s2y.resolve_spotify_source(cli, config) == expected


def test_resolve_spotify_source_rejects_unknown():
    with pytest.raises(ValueError):
        s2y.resolve_spotify_source(None, "scrape")


def make_exporter(source, monkeypatch, api=None, web=None):
    exporter = s2y.SpotifyToYouTubeMusic.__new__(s2y.SpotifyToYouTubeMusic)
    exporter.spotify_source = source
    exporter.spotify = api
    calls = []

    def fake_web(url):
        calls.append(url)
        if isinstance(web, Exception):
            raise web
        return web

    monkeypatch.setattr(exporter, "get_spotify_playlist_from_web", fake_web)
    return exporter, calls


class BrokenApi:
    def playlist(self, playlist_id):
        raise RuntimeError("Refresh token revoked")


def test_web_source_never_calls_api(monkeypatch):
    exporter, calls = make_exporter("web", monkeypatch, api=None, web={"name": "mint", "tracks": []})
    result = exporter.get_spotify_playlist("37i9dQZF1DX4dyzvuaRJ0n")
    assert result["name"] == "mint"
    assert calls == ["https://open.spotify.com/playlist/37i9dQZF1DX4dyzvuaRJ0n"]


def test_web_source_failure_exits(monkeypatch):
    exporter, _ = make_exporter("web", monkeypatch, web=RuntimeError("page changed"))
    with pytest.raises(SystemExit):
        exporter.get_spotify_playlist("abc")


def test_auto_source_falls_back_to_web(monkeypatch):
    exporter, calls = make_exporter("auto", monkeypatch, api=BrokenApi(), web={"name": "mint", "tracks": []})
    assert exporter.get_spotify_playlist("abc")["name"] == "mint"
    assert len(calls) == 1


def test_api_source_does_not_fall_back(monkeypatch):
    exporter, calls = make_exporter("api", monkeypatch, api=BrokenApi(), web={"name": "mint", "tracks": []})
    with pytest.raises(SystemExit):
        exporter.get_spotify_playlist("abc")
    assert calls == []
