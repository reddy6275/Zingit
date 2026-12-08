"""Tests for all 11 server-rendered Jinja2 page routes and accessibility landmarks."""

import pytest


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/auth",
        "/dashboard",
        "/report/lost",
        "/report/found",
        "/matches",
        "/matches/m_demo",
        "/verify/m_demo",
        "/cases",
        "/agents",
        "/notifications",
        "/recovery/m_demo",
    ],
)
def test_all_screens_render_cleanly_with_accessibility_landmarks(client, path):
    res = client.get(path)
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert '<html lang="en">' in html
    assert 'href="#main-content"' in html
    assert 'id="main-content"' in html
    assert 'id="reduce-motion-btn"' in html
    assert "FINDINGIT" in html
