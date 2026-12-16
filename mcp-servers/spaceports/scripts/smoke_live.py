"""Explicit, opt-in live test of the packaged stdio launch and public BTS source."""
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def run():
    root = Path(__file__).resolve().parents[1]
    config = json.loads((root / "mcp.json").read_text())["mcpServers"]["spaceports"]
    command = shutil.which(config["command"])
    if command is None:
        raise RuntimeError("uv must be on PATH")
    args = [arg.replace("${PLUGIN_ROOT}", str(root)) for arg in config["args"]]
    params = StdioServerParameters(command=command, args=args, cwd=str(root), env=dict(os.environ))
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "checks": []}
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as session:
            await session.initialize()
            discovered = await session.list_tools()
            names = {tool.name for tool in discovered.tools}
            assert names == {"spaceports_source_info","list_spaceports","get_spaceport","nearby_spaceports","spaceports_geojson"}
            assert all(tool.annotations.readOnlyHint and tool.outputSchema for tool in discovered.tools)
            report["tools"] = sorted(names)
            async def call(name,args):
                result = await session.call_tool(name,args)
                if result.isError:
                    raise RuntimeError(f"{name} failed: {result.content}")
                assert isinstance(result.structuredContent,dict), f"{name} did not return structured content"
                report["checks"].append(name)
                return result.structuredContent
            source = await call("spaceports_source_info",{})
            assert source["current_authorization_verified"] is False
            report["source"] = source
            all_sites = await call("list_spaceports",{})
            assert all_sites["count"] > 0
            report["live_site_count"] = all_sites["count"]
            texas = await call("list_spaceports",{"state":"TX"})
            assert texas["count"] > 0
            assert all(row["state"] == "Texas" for row in texas["spaceports"])
            report["texas_site_count"] = texas["count"]
            detail = await call("get_spaceport",{"spaceport_id":texas["spaceports"][0]["id"]})
            assert detail["spaceport"]["state"] == "Texas"
            near = await call("nearby_spaceports",{"latitude":34.64820179,"longitude":-86.77457418,"radius_km":1})
            assert near["count"] >= 1
            assert near["spaceports"][0]["distance_km"] < 1
            geo = await call("spaceports_geojson",{"state":"TX"})
            assert geo["type"] == "FeatureCollection" and len(geo["features"]) == texas["count"]
            for feature in geo["features"]:
                assert feature["geometry"]["type"] == "Point"
                lon,lat = feature["geometry"]["coordinates"]
                assert -180 <= lon <= 180 and -90 <= lat <= 90
            bad = await session.call_tool("list_spaceports",{"state":"NOT_A_STATE"})
            assert bad.isError
            report["checks"].append("invalid state returns MCP isError")
    print(json.dumps(report,indent=2))


if __name__ == "__main__":
    asyncio.run(run())
