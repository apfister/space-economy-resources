"""Read U.S. Bureau of Economic Analysis (BEA) data through the public BEA API.

Needs a free BEA API key: BEA_API_KEY in the server's environment, or a bearer token on streamable HTTP
requests. Local MCP server: stdio by default, or streamable HTTP via main_http."""

import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers
from starlette.responses import PlainTextResponse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BEA_SOURCE = "Bureau of Economic Analysis API"
BEA_BASE_URL = "https://apps.bea.gov/api/data"
KEY_SIGNUP_URL = "https://apps.bea.gov/api/signup/"
DEFAULT_PARAMETERS = {"TableName": "T10101", "Frequency": "A", "Year": "2022"}
READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True}

mcp = FastMCP("bea-economic-data", instructions=(
    "U.S. Bureau of Economic Analysis data: GDP, personal income, and national, industry and regional accounts. "
    "Use bea_list_datasets or bea_search_datasets to choose a dataset, then bea_get_data with that dataset's "
    "parameters, for example NIPA with TableName, Frequency and Year. Keep requests narrow (one table, a few "
    "years, specific areas), because whole tables can be very large. Every call needs a BEA API key."
))


def _beaapi():
    from . import beaapi  # pandas loads on first use, so the server starts quickly

    return beaapi


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _usable_key(value) -> str:
    # Some MCP hosts pass an unset variable through as the literal placeholder, e.g. "${BEA_API_KEY}".
    value = (value or "").strip()
    return "" if re.fullmatch(r"\$\{[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*", value) else value


def _sanitize_error(message: Any) -> str:
    text = str(message)
    text = re.sub(r"(?i)(userid=)[^&\s]+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)(user_id=)[^&\s]+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)(api_key=)[^&\s]+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)(invalid api key:\s*)\S+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+", "Bearer [REDACTED]", text)
    return text


def _bearer_token() -> str:
    """The bearer token on the current streamable HTTP request, if any."""
    auth = get_http_headers(include={"authorization"}).get("authorization", "")
    return _usable_key(auth[len("bearer "):]) if auth.lower().startswith("bearer ") else ""


def _resolve_key() -> str:
    return _bearer_token() or _usable_key(os.environ.get("BEA_API_KEY"))


def _json_default(value: Any):
    # pandas marks missing values with pd.NA (string columns) and NaT (dates); compare by type to avoid importing it.
    return None if type(value).__name__ in ("NAType", "NaTType") else str(value)


def _json_safe(payload: dict) -> dict:
    # pandas results carry dates, and NaN for suppressed values. JSON has neither: dates become strings, NaN null.
    return json.loads(json.dumps(payload, default=_json_default), parse_constant=lambda _: None)


def _credential_error(query: dict) -> dict:
    return _json_safe({
        "success": False,
        "source": BEA_SOURCE,
        "retrieved_at": _utc_now(),
        "query": query,
        "error": f"Missing BEA API key. Get a free key at {KEY_SIGNUP_URL} and set BEA_API_KEY where your AI tool "
                 "starts this server.",
        "requires_credential": "BEA_API_KEY",
        "credential_sources": ["request_bearer_token", "BEA_API_KEY environment variable"],
    })


def _error_response(error: Any, query: dict | None = None) -> dict:
    return _json_safe({
        "success": False,
        "source": BEA_SOURCE,
        "retrieved_at": _utc_now(),
        "query": query or {},
        "error": _sanitize_error(error),
    })


def _success_response(query: dict, payload: dict) -> dict:
    return _json_safe({
        "success": True,
        "source": BEA_SOURCE,
        "source_url": BEA_BASE_URL,
        "query": query,
        "retrieved_at": _utc_now(),
        **payload,
    })


def _bea_source_metadata(result: Any, expected_dataset: str) -> dict[str, Any]:
    attrs = getattr(result, "attrs", {})
    if not isinstance(attrs, dict):
        raise ValueError("BEA result attrs must be a mapping")
    raw_params = attrs.get("params")
    if not isinstance(raw_params, list) or not raw_params:
        raise ValueError("BEA result attrs.params must contain RequestParam records")
    params: dict[str, Any] = {}
    for index, record in enumerate(raw_params):
        if not isinstance(record, dict):
            raise ValueError(f"BEA RequestParam {index} must be an object")
        name = record.get("ParameterName")
        value = record.get("ParameterValue")
        if not isinstance(name, str) or not name.strip() or value in (None, ""):
            raise ValueError(f"BEA RequestParam {index} is missing name or value")
        normalized_name = name.strip().lower()
        if normalized_name == "userid":
            continue
        if normalized_name in params:
            raise ValueError(f"BEA RequestParam repeats {normalized_name}")
        params[normalized_name] = value
    dataset = str(params.get("datasetname", "")).strip()
    if not dataset or dataset.casefold() != expected_dataset.strip().casefold():
        raise ValueError("BEA response dataset identity does not match requested dataset")
    frequency = str(params.get("frequency", "")).strip().upper()
    cadence = {"A": "annual", "ANNUAL": "annual", "Q": "quarterly", "QUARTERLY": "quarterly", "M": "monthly",
               "MONTHLY": "monthly"}.get(frequency)
    if cadence is None:
        year = str(params.get("year", "")).strip()
        cadence = "annual" if year else None
    return {
        "dataset": dataset,
        "method": params.get("method"),
        "cadence": cadence,
        "request_parameters": dict(sorted(params.items())),
        "response_size": attrs.get("response_size"),
        "release_date": attrs.get("release_date"),
    }


@mcp.tool(annotations=READ_ONLY)
def bea_get_data(datasetname: str = "NIPA", parameters_json: str = json.dumps(DEFAULT_PARAMETERS)) -> dict:
    """Get rows from a BEA data table.

    datasetname: a BEA dataset such as NIPA, Regional, GDPbyIndustry or FixedAssets (see bea_list_datasets).
    parameters_json: a JSON object of that dataset's parameters, for example
    {"TableName": "T10101", "Frequency": "A", "Year": "2022"} for NIPA. Narrow Year and area parameters,
    because whole tables can be very large.
    Rows come back as records. Values BEA suppresses or does not publish are usually null.
    """
    logger.info("Getting BEA data from %s with params: %s", datasetname, parameters_json)
    query: dict[str, Any] = {"datasetname": datasetname}
    try:
        params = json.loads(parameters_json) if parameters_json else dict(DEFAULT_PARAMETERS)
    except json.JSONDecodeError:
        params = None
    if not isinstance(params, dict):
        return _error_response("parameters_json must be a JSON object, for example "
                               + json.dumps(DEFAULT_PARAMETERS) + ".", query)
    query["parameters"] = params
    key = _resolve_key()
    if not key:
        return _credential_error(query)
    try:
        result = _beaapi().get_data(key, datasetname, **params)
        rows = result.to_dict("records")
        return _success_response(query, {"source_metadata": _bea_source_metadata(result, datasetname),
                                         "rows": rows, "row_count": len(rows)})
    except Exception as e:
        logger.error("Error getting BEA data: %s", _sanitize_error(e))
        return _error_response(e, query)


@mcp.tool(annotations=READ_ONLY)
def bea_list_datasets() -> dict:
    """List BEA datasets with their descriptions."""
    key = _resolve_key()
    if not key:
        return _credential_error({})
    try:
        datasets = _beaapi().get_data_set_list(key).to_dict("records")
        return _success_response({}, {"datasets": datasets, "count": len(datasets)})
    except Exception as e:
        logger.error("Error getting dataset list: %s", _sanitize_error(e))
        return _error_response(e)


@mcp.tool(annotations=READ_ONLY)
def bea_search_datasets(search_term: str = "GDP", fuzzy: bool = False) -> dict:
    """Search BEA dataset names and descriptions for a term, ignoring case.

    With fuzzy=True and no exact matches, matches datasets containing the term's first three letters.
    """
    query = {"search_term": search_term, "fuzzy": fuzzy}
    key = _resolve_key()
    if not key:
        return _credential_error(query)
    try:
        rows = _beaapi().get_data_set_list(key).to_dict("records")
        term = (search_term or "").lower()
        matches = [row for row in rows if term in " ".join(str(v) for v in row.values()).lower()]
        if fuzzy and not matches and term:
            matches = [row for row in rows if any(term[:3] in str(v).lower() for v in row.values())]
        return _success_response(query, {"search_term": search_term, "results": matches, "count": len(matches)})
    except Exception as e:
        logger.error("Error searching metadata: %s", _sanitize_error(e))
        return _error_response(e, query)


@mcp.custom_route("/health", methods=["GET"])
async def health(request):
    return PlainTextResponse("ok")


def main():
    # The vendored BEA client print()s notices. While serving, stdio points fd 1 at stderr, so flush each line at
    # once; buffered output would be flushed at exit, after fd 1 is the protocol pipe again.
    sys.stdout.reconfigure(line_buffering=True)
    mcp.run(transport="stdio", show_banner=False)


def main_http():
    """Serve over streamable HTTP for MCP hosts that connect by URL. /health answers "ok"."""
    mcp.run(transport="http", show_banner=False,
            host=os.environ.get("BEA_MCP_HOST", "127.0.0.1"),
            port=int(os.environ.get("BEA_MCP_PORT", "8769")))


if __name__ == "__main__":
    main()
