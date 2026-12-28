"""The MCP surface as a client sees it: server info, tool list and annotations."""

from __future__ import annotations

from importlib.metadata import version

from mcp.client.client import Client

from volvo_selekt_mcp import __version__, server


def test_package_version_matches_metadata():
    assert __version__ == version("volvo-selekt-mcp")


async def test_handshake_reports_name_and_version_and_read_only_tools():
    async with Client(server.mcp) as client:
        info = client.server_info
        assert info is not None and info.name == "volvo-selekt" and info.version == __version__
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == {"search_cars", "get_car"}
    for tool in tools.values():
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
