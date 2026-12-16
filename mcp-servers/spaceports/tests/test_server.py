"""Verify the published tool contract with real SDK dispatch and fixture HTTP."""
import unittest
import httpx
from test_client import FEATURES, METADATA
from spaceports_mcp.client import SpaceportsClient
try:
    from spaceports_mcp.server import create_server
except ImportError:
    create_server=None


class ServerTests(unittest.IsolatedAsyncioTestCase):
    def server(self):
        if create_server is None:
            self.fail('MCP tools are not implemented yet')
        def handler(request):
            return httpx.Response(200,json=FEATURES if request.url.path.endswith('/query') else METADATA)
        http=httpx.Client(transport=httpx.MockTransport(handler))
        self.addCleanup(http.close)
        return create_server(SpaceportsClient(http_client=http))

    async def test_discovered_tools_declare_read_only_and_required_location_inputs(self):
        tools=await self.server().list_tools()
        self.assertEqual({t.name for t in tools},{'spaceports_source_info','list_spaceports','get_spaceport','nearby_spaceports','spaceports_geojson'})
        for tool in tools:
            self.assertTrue(tool.annotations.readOnlyHint)
            self.assertFalse(tool.annotations.destructiveHint)
        nearby=next(t for t in tools if t.name=='nearby_spaceports')
        self.assertEqual(set(nearby.inputSchema['required']),{'latitude','longitude'})

    async def test_mcp_filter_dispatch_returns_structured_results(self):
        content,structured=await self.server().call_tool('list_spaceports',{'state':'TX'})
        self.assertEqual(structured['count'],4)
        self.assertEqual([x['id'] for x in structured['spaceports']],[15,16,17,18])

    async def test_mcp_geojson_dispatch_preserves_coordinate_order(self):
        content,structured=await self.server().call_tool('spaceports_geojson',{'state':'AL'})
        self.assertEqual(structured['type'],'FeatureCollection')
        lon,lat=structured['features'][0]['geometry']['coordinates']
        self.assertAlmostEqual(lon,-86.77457418)
        self.assertAlmostEqual(lat,34.64820179)

    async def test_invalid_filter_raises_instead_of_success_with_no_records(self):
        from mcp.server.fastmcp.exceptions import ToolError
        with self.assertRaises(ToolError):
            await self.server().call_tool('list_spaceports',{'state':'NOT_A_STATE'})
