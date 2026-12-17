# SPDX-FileCopyrightText: 2026 Bingqing Liu
#
# SPDX-License-Identifier: MIT
"""Plot public, native-footprint previews of matching EMIT and Sentinel-2 scenes."""

from functools import lru_cache
from io import BytesIO
from urllib.parse import urlsplit

_CMR = "https://cmr.earthdata.nasa.gov/search/granules.json"
_STAC = "https://earth-search.aws.element84.com/v1/search"


def _public_nasa_preview(document):
    for row in document["feed"]["entry"]:
        for link in row.get("links", []):
            href = link.get("href", "")
            parts = urlsplit(href)
            if (
                parts.scheme == "https"
                and parts.netloc == "data.lpdaac.earthdatacloud.nasa.gov"
                and parts.path.startswith("/lp-prod-public/")
                and parts.path.endswith(".png")
            ):
                return href
    return None


def _public_s2_preview(document, product):
    for row in document["features"]:
        if row["properties"].get("s2:product_uri") != product:
            continue
        href = row.get("assets", {}).get("thumbnail", {}).get("href", "")
        parts = urlsplit(href)
        if parts.scheme == "https" and (
            (
                parts.netloc == "sentinel-cogs.s3.us-west-2.amazonaws.com"
                and parts.path.startswith("/sentinel-s2-l2a-cogs/")
            )
            or (
                parts.netloc
                == "e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com"
                and parts.path.startswith("/sentinel-2-c1-l2a/")
            )
        ):
            return href
    return None


def plot_emit_s2_pair_previews(pairs, bbox, *, timeout=30):
    """Plot one row of public RGB previews per Level-2A catalog match.

    Args:
        pairs: The Level-2A rows returned by search_emit_s2_pairs.
        bbox: The west, south, east, north search box used for the pairs.
        timeout: Timeout in seconds for each catalog or preview request.

    Returns:
        A matplotlib Figure, including a placeholder for a missing exact
        preview. The chart is for visual screening only: the provider browse
        images can differ in extent, orientation, and color stretch. No
        credentials, full-scene downloads, or spatial alignment are used.
    """
    import matplotlib.pyplot as plt
    import requests
    from PIL import Image

    pairs = list(pairs)
    bbox = ",".join(str(v) for v in bbox)
    if any(p.get("emit_level") != "L2A" or p.get("s2_level") != "L2A" for p in pairs):
        raise ValueError("Pass Level-2A pairs from search_emit_s2_pairs.")
    fig, axes = plt.subplots(
        max(1, len(pairs)), 2, figsize=(10, 3.3 * max(1, len(pairs))), squeeze=False
    )
    if not pairs:
        for ax in axes[0]:
            ax.axis("off")
        fig.text(0.5, 0.5, "No matching pairs to preview.", ha="center", va="center")
        return fig

    def get(url, *, nasa_browse=False, **kwargs):
        response = requests.get(url, timeout=timeout, allow_redirects=False, **kwargs)
        if nasa_browse and response.is_redirect:
            target = urlsplit(response.headers.get("Location", ""))
            if (
                target.scheme != "https"
                or target.netloc != "d1nklfio7vscoe.cloudfront.net"
                or "/lp-prod-public.s3.us-west-2.amazonaws.com/" not in target.path
                or not target.path.endswith(".png")
            ):
                raise requests.HTTPError("Unexpected redirect from the NASA thumbnail.")
            response = requests.get(
                target.geturl(), timeout=timeout, allow_redirects=False
            )
        response.raise_for_status()
        if response.status_code != 200:
            raise requests.HTTPError("Catalog or preview returned a non-200 response.")
        return response

    @lru_cache(maxsize=64)
    def preview(sensor, item_id, timestamp):
        try:
            if sensor == "EMIT":
                href = _public_nasa_preview(
                    get(_CMR, params={"concept_id": item_id}).json()
                )
            else:
                day = timestamp[:10]
                href = _public_s2_preview(
                    get(
                        _STAC,
                        params={
                            "collections": "sentinel-2-l2a",
                            "bbox": bbox,
                            "datetime": f"{day}T00:00:00Z/{day}T23:59:59.999999Z",
                            "limit": 100,
                        },
                    ).json(),
                    item_id,
                )
            if href:
                with Image.open(
                    BytesIO(get(href, nasa_browse=sensor == "EMIT").content)
                ) as thumbnail:
                    return thumbnail.convert("RGB")
        except (requests.RequestException, KeyError, TypeError, ValueError, OSError):
            pass
        return None

    for i, (pair, (left, right)) in enumerate(zip(pairs, axes)):
        for ax, sensor, item_id, timestamp in (
            (left, "EMIT", pair["emit_id"], pair["emit_datetime"]),
            (right, "Sentinel-2 MSI", pair["s2_product"], pair["s2_datetime"]),
        ):
            rgb = preview(sensor, item_id, timestamp)
            if rgb is None:
                ax.text(
                    0.5,
                    0.5,
                    "Exact public preview unavailable",
                    ha="center",
                    va="center",
                )
            else:
                ax.imshow(rgb)
            ax.set_title(
                f"Pair {i} | {sensor} | {timestamp[:10]} | gap {pair['time_gap_hours']:.1f} h"
            )
            ax.axis("off")
    fig.suptitle("Catalog RGB previews (not co-registered)")
    fig.tight_layout()
    return fig


def _rgb_thumbnail(response):
    """Return only a successfully served, small browse image."""
    from PIL import Image

    response.raise_for_status()
    if response.status_code != 200 or len(response.content) > 4_000_000:
        return None
    with Image.open(BytesIO(response.content)) as picture:
        if max(picture.size) > 2048:
            return None
        return picture.convert("RGB")


def plot_s2_planetscope_pair_previews(pairs, bbox, *, api_key, timeout=25):
    """Show every returned pair using provider RGB browse thumbnails.

    Args:
        pairs: Catalog matches from search_s2_planetscope_pairs, in table order.
        bbox: The search area in west, south, east, north order.
        api_key: Planet Data API key, used only for the Planet thumbnail.
        timeout: Timeout in seconds per request.

    Returns:
        Matplotlib figure. Pair numbers are zero-based. If the provider does
        not supply an exact preview, show a placeholder without substituting
        another image. Browse views are not aligned; no orders are placed and
        no full reflectance products are downloaded.
    """
    import re

    import matplotlib.pyplot as plt
    import requests

    pairs = list(pairs)
    if pairs and not api_key:
        raise ValueError("Pass a Planet Data API key to preview PlanetScope scenes.")
    bbox_arg = ",".join(str(v) for v in bbox)
    fig, axes = plt.subplots(
        max(1, len(pairs)), 2, figsize=(10, 3.2 * max(1, len(pairs))), squeeze=False
    )

    @lru_cache(maxsize=128)
    def s2_preview(product, day):
        try:
            response = requests.get(
                _STAC,
                params={
                    "collections": "sentinel-2-l2a,sentinel-2-c1-l2a",
                    "bbox": bbox_arg,
                    "datetime": f"{day}T00:00:00Z/{day}T23:59:59.999999Z",
                    "limit": 100,
                },
                timeout=timeout,
                allow_redirects=False,
            )
            response.raise_for_status()
            if response.status_code != 200:
                return None
            url = _public_s2_preview(response.json(), product)
            if url:
                return _rgb_thumbnail(
                    requests.get(url, timeout=timeout, allow_redirects=False)
                )
        except (requests.RequestException, KeyError, TypeError, ValueError, OSError):
            return None
        return None

    @lru_cache(maxsize=128)
    def planet_preview(scene):
        if not re.fullmatch(r"[A-Za-z0-9_]{1,80}", scene):
            return None
        url = f"https://tiles.planet.com/data/v1/item-types/PSScene/items/{scene}/thumb"
        try:
            return _rgb_thumbnail(
                requests.get(
                    url,
                    params={"width": 256},
                    auth=(api_key, ""),
                    timeout=timeout,
                    allow_redirects=False,
                )
            )
        except (requests.RequestException, TypeError, ValueError, OSError):
            return None

    if not pairs:
        for axis in axes[0]:
            axis.axis("off")
        fig.text(0.5, 0.5, "No matching pairs to preview.", ha="center", va="center")
        return fig

    for index, (pair, (left, right)) in enumerate(zip(pairs, axes)):
        date = pair["s2_datetime"][:10]
        gap = round(pair["time_gap_hours"] * 3600)
        for ax, sensor, preview in (
            (left, "Sentinel-2 MSI", s2_preview(pair["s2_product"], date)),
            (right, "PlanetScope", planet_preview(pair["planet_id"])),
        ):
            if preview is None:
                ax.text(0.5, 0.5, "Exact preview unavailable", ha="center", va="center")
            else:
                ax.imshow(preview)
            ax.set_title(f"Pair {index} | {sensor} | {date} | {gap} s")
            ax.axis("off")
    fig.suptitle("Catalog RGB previews (not aligned)")
    fig.tight_layout()
    return fig
