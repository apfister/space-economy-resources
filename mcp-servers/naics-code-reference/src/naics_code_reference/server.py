"""NAICS Code Reference: four read-only MCP tools over the space-economy Combined Sheet."""
import os
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .reference import NaicsReference


def create_server(reference: NaicsReference | None = None) -> FastMCP:
    ref = reference or NaicsReference()
    server = FastMCP(
        "NAICS Code Reference",
        instructions=(
            "Space-economy NAICS code reference from the Combined Sheet of the 'NAICS Codes for Space Economy.xlsx' workbook. "
            "Use it to pick, explain and caveat industry codes before querying establishment or Census data. "
            "Cite the workbook and sheet, and state that baskets and scores are a draft analyst judgment "
            "(basket_version), not an official Census definition. Always surface each code's caveat. "
            "8-digit extensions are not official NAICS codes. Data is a bundled snapshot; check imported_at."
        ),
    )
    annotations = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=annotations, structured_output=True)
    def naics_reference_info() -> dict[str, Any]:
        """Source workbook, snapshot date, field list, counts by level and basket, allowed basket/segment values, and data-quality notes."""
        return ref.info()

    @server.tool(annotations=annotations, structured_output=True)
    def search_naics_codes(query: str | None = None, basket: str | None = None, segment: str | None = None,
                           code_level: str | None = None, min_score: int | None = None,
                           selected_only: bool = False, parent_code: str | None = None,
                           sort: str = "code", limit: int = 25) -> dict[str, Any]:
        """Find space-economy codes. query: words that must all appear (code, title, relevance, rationale, caveat, companies).
        basket/segment: exact names from naics_reference_info (case-insensitive). code_level: 6-digit, 8-digit or range.
        min_score 0-100 (only scored rows). selected_only: rows marked Selected. parent_code: list 8-digit extensions of a 6-digit code.
        sort: code or score. limit 1-200. Returns summaries; call get_naics_code for full detail."""
        return ref.search(query, basket, segment, code_level, min_score, selected_only, parent_code, sort, limit)

    @server.tool(annotations=annotations, structured_output=True)
    def get_naics_code(code: str) -> dict[str, Any]:
        """Full record for one code (6-digit or 8-digit; spaces/dashes ignored), with rationale, caveat, example companies,
        Census source URL, its parent and its 8-digit children. 8-digit codes not listed individually fall back to a matching code range."""
        return ref.get(code)

    @server.tool(annotations=annotations, structured_output=True)
    def naics_basket_summary() -> dict[str, Any]:
        """Scored codes grouped by basket (Core, Government, Direct mixed, Enabling, Extended) and segment, highest score first."""
        return ref.basket_summary()

    return server


def main():
    create_server().run(transport="stdio")


def main_http():
    """Serve over streamable HTTP for MCP hosts that connect by URL."""
    server = create_server()
    server.settings.host = os.environ.get("NAICS_MCP_HOST", "127.0.0.1")
    server.settings.port = int(os.environ.get("NAICS_MCP_PORT", "8766"))
    server.run(transport="streamable-http")


if __name__ == "__main__":
    main()
