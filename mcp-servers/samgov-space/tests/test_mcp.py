import json

import anyio
import httpx
from mcp.shared.memory import create_connected_server_and_client_session

from samgov_space.client import SamGovClient
from samgov_space import server


def test_tools_discoverable_and_missing_key_is_mcp_error():
    async def scenario():
        app = server.create_server(SamGovClient(""))
        async with create_connected_server_and_client_session(app) as session:
            listing = await session.list_tools()
            assert {t.name for t in listing.tools} == {
                "samgov_status", "search_space_opportunities", "search_opportunities", "get_opportunity",
                "get_notice_description",
                "bulk_dataset_info", "search_bulk_notices", "summarize_bulk_notices", "get_bulk_notice"}
            assert all(t.annotations.readOnlyHint for t in listing.tools)
            status = await session.call_tool("samgov_status", {})
            assert status.structuredContent["api_key_configured"] is False
            failed = await session.call_tool("search_space_opportunities", {"terms": ["satellite"]})
            assert failed.isError
            assert "SAM_API_KEY" in str(failed.content)
    anyio.run(scenario)


def test_space_search_returns_data_through_real_mcp_serialization():
    async def scenario():
        def handler(req):
            return httpx.Response(200, json={"totalRecords": 1, "opportunitiesData": [{
                "noticeId": "a" * 32, "title": "Satellite tracking", "active": "Yes",
                "postedDate": "2026-10-20", "responseDeadLine": None}]})
        api = SamGovClient("synthetic-key", http=httpx.Client(transport=httpx.MockTransport(handler)))
        app = server.create_server(api)
        async with create_connected_server_and_client_session(app) as session:
            result = await session.call_tool("search_space_opportunities", {"terms": ["satellite"]})
            assert not result.isError
            data = result.structuredContent
            assert data["opportunities"][0]["title"] == "Satellite tracking"
            assert data["search_scope"] == "title"
            assert "synthetic-key" not in json.dumps(data)
    anyio.run(scenario)
