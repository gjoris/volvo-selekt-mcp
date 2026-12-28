"""Live smoke test over stdio: spawns the server, lists tools, searches near Berlaar.

Usage: uv run python scripts/smoke_stdio.py [--detail]
"""

from __future__ import annotations

import asyncio
import json
import sys

from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters


async def main() -> int:
    params = StdioServerParameters(command="uv", args=["run", "--quiet", "volvo-selekt-mcp"])
    async with Client(params) as client:
        tools = await client.list_tools()
        print("tools:", [t.name for t in tools.tools])

        res = await client.call_tool(
            "search_cars", {"fuel": "electric", "latitude": 51.12, "longitude": 4.66, "radius_km": 50, "max_results": 300}
        )
        data = res.structured_content or json.loads(res.content[0].text)
        if "result" in data and "cars" not in data:
            data = data["result"]
        print(f"total={data['total_matching_api']} returned={data['returned']} dupes={data['likely_duplicates']}")
        er = [
            c
            for c in data["cars"]
            if (c.get("ex30_type") or {}).get("type") == "extended_range"
            and any(k in (c["dealer"] or "") for k in ("Vermant Selekt Center", "Vermant Antwerpen Noord", "De Keulenaer Beveren"))
        ]
        for c in er:
            dup = " DUBBEL" if c["likely_duplicate_of"] else ""
            print(f"  {c['dealer']:<26} {c['town']:<30} {c['distance_km']:>5} km  {c['price_eur']:>8.0f} EUR  "
                  f"{c['mileage_km']:>6} km  WLTP {c['wltp_km']}  {c['version'][:40]}{dup}")
        towns = {c["dealer"] for c in er}
        ok = {"Vermant Selekt Center", "De Keulenaer Beveren"} <= towns and "Vermant Antwerpen Noord" in towns
        print("EX30 ER at Vermant Mechelen/Brecht + De Keulenaer Beveren:", ok)

        if "--detail" in sys.argv and er:
            res = await client.call_tool("get_car", {"car_id": er[0]["url"]})
            detail = res.structured_content or json.loads(res.content[0].text)
            detail = detail.get("result", detail)
            print(json.dumps({k: detail[k] for k in ("model", "version", "reserved", "flags", "dealer_contact", "warranty")},
                             ensure_ascii=False, indent=1)[:2500])
        return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
