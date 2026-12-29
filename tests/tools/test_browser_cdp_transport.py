"""Shared CDP transport: endpoint resolution and sync bridge."""

import asyncio
from unittest.mock import patch

import tools.browser_cdp_transport as cdp


def test_resolve_cdp_endpoint_prefers_config_override():
    with patch("tools.browser_tool._get_cdp_override", return_value="ws://override"), \
         patch("tools.browser_surface.surface_mode_active", return_value=True), \
         patch("tools.browser_surface.surface_status", return_value={"cdp_url": "ws://surface"}):
        assert cdp.resolve_cdp_endpoint() == "ws://override"


def test_resolve_cdp_endpoint_falls_back_to_surface():
    with patch("tools.browser_tool._get_cdp_override", return_value=""), \
         patch("tools.browser_surface.surface_mode_active", return_value=True), \
         patch("tools.browser_surface.surface_status", return_value={"cdp_url": "ws://surface"}):
        assert cdp.resolve_cdp_endpoint() == "ws://surface"


def test_resolve_cdp_endpoint_empty_when_no_cdp():
    with patch("tools.browser_tool._get_cdp_override", return_value=""), \
         patch("tools.browser_surface.surface_mode_active", return_value=False):
        assert cdp.resolve_cdp_endpoint() == ""


def test_run_async_outside_loop():
    async def work():
        await asyncio.sleep(0)
        return 42

    assert cdp.run_async(work()) == 42


def test_run_async_inside_loop():
    async def main():
        async def work():
            return "ok"
        return cdp.run_async(work())

    assert asyncio.run(main()) == "ok"
