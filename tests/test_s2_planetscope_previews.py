# SPDX-FileCopyrightText: 2026 Bingqing Liu
#
# SPDX-License-Identifier: MIT

"""Tests for the exact-product Sentinel-2 MSI and PlanetScope browse gallery."""

from io import BytesIO

import pytest
import requests

plt = pytest.importorskip("matplotlib.pyplot")
Image = pytest.importorskip("PIL.Image")

from hypercoast import plot_s2_planetscope_pair_previews


def test_every_pair_and_previews_only(monkeypatch):
    """Render both rows, reuse common thumbnails, and confine Planet credentials."""
    product = "S2A_TEST.SAFE"
    sentinel_thumbnail = (
        "https://e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com/"
        "sentinel-2-c1-l2a/example/L2A_PVI.jpg"
    )
    body = BytesIO()
    Image.new("RGB", (12, 12), "green").save(body, format="PNG")
    planet_calls = []

    class Response:
        status_code = 200
        content = body.getvalue()

        def raise_for_status(self):
            pass

        def json(self):
            return {
                "features": [
                    {
                        "properties": {"s2:product_uri": product},
                        "assets": {"thumbnail": {"href": sentinel_thumbnail}},
                    }
                ]
            }

    def get(url, **kwargs):
        assert not kwargs["allow_redirects"]
        if url.startswith("https://tiles.planet.com/"):
            assert url.endswith("/PSScene/items/example_1/thumb")
            assert kwargs["auth"] == ("test-key", "")
            assert kwargs["params"] == {"width": 256}
            planet_calls.append(url)
        else:
            assert "auth" not in kwargs
            assert url == sentinel_thumbnail or url.endswith("/v1/search")
        return Response()

    monkeypatch.setattr(requests, "get", get)
    pair = {
        "s2_product": product,
        "s2_datetime": "2024-04-15T16:25:25Z",
        "planet_id": "example_1",
        "time_gap_hours": 38 / 3600,
    }
    fig = plot_s2_planetscope_pair_previews(
        [pair, {**pair, "planet_id": "invalid/path"}],
        (-85.5, 29.5, -85.0, 30),
        api_key="test-key",
    )
    try:
        assert len(fig.axes) == 4
        assert [len(ax.images) for ax in fig.axes] == [1, 1, 1, 0]
        assert [ax.get_title().split(" | ")[0] for ax in fig.axes] == [
            "Pair 0",
            "Pair 0",
            "Pair 1",
            "Pair 1",
        ]
        assert len(planet_calls) == 1
    finally:
        plt.close(fig)
