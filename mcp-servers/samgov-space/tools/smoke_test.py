import json
import os
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

root = Path(__file__).resolve().parents[1]
config = json.loads((root / 'mcp.json').read_text())['mcpServers']['samgov-space']
args = [a.replace('${PLUGIN_ROOT}', str(root)) for a in config['args']]

async def main():
    env = dict(os.environ)
    env.pop('SAM_API_KEY', None)
    params = StdioServerParameters(command=config['command'], args=args, cwd=str(root), env=env)
    with anyio.fail_after(40):
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                listing = await session.list_tools()
                assert len(listing.tools) == 8
                status = await session.call_tool('samgov_status', {})
                assert status.structuredContent['api_key_configured'] is False
                failure = await session.call_tool('search_space_opportunities', {'terms':['satellite']})
                assert failure.isError
                bulk = await session.call_tool('search_bulk_notices', {'query': 'satellite', 'limit': 1})
                assert not bulk.isError and bulk.structuredContent['total_matches'] > 0
                print(json.dumps({'transport':'stdio', 'server':init.serverInfo.name,
                                  'tools':[t.name for t in listing.tools],
                                  'status_call':'passed', 'missing_key_error':'passed',
                                  'bulk_search_without_key':'passed',
                                  'live_samgov_search':'not run - no key supplied'}, indent=2))

anyio.run(main)
