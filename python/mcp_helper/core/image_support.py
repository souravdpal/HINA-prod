"""Sizing policies shared by image search routing and MCP calls."""

from __future__ import annotations


def image_search_timeout_seconds(max_results: object, base_timeout: int) -> int:
    """Allow Bing time to paginate in proportion to the requested result count."""
    try:
        requested = max(1, int(max_results))
    except (TypeError, ValueError, OverflowError):
        requested = 20
    pages = (requested + 34) // 35
    return max(int(base_timeout), 45 + pages * 15)
