"""Exercise the installed console script through the real MCP stdio transport."""

import asyncio
import json
import os
import shutil
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

TOOLS = {
    "search_pubmed",
    "list_result_files",
    "analyze_research_keywords",
    "analyze_publication_count",
    "generate_comprehensive_analysis",
}


async def call(session, tool, **args):
    result = await session.call_tool(tool, arguments=args)
    assert not result.isError, result.content
    data = result.structuredContent or json.loads(result.content[0].text)
    assert data.get("success"), data
    return data


async def exercise(directory: Path, live: bool):
    command = shutil.which("pubmearch_mcp")
    assert command, "Install the project first with python -m pip install '.[test]'"
    env = {"PUBMEARCH_RESULTS_DIR": str(directory)}
    if live:
        env["NCBI_USER_EMAIL"] = os.environ["NCBI_USER_EMAIL"]
    params = StdioServerParameters(command=command, env=env)
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            assert {tool.name for tool in (await session.list_tools()).tools} == TOOLS
            if live:
                response = await call(
                    session, "search_pubmed", advanced_search="31452104[PMID]", max_results=1
                )
                assert response["article_count"] == response["total_hits"] == 1
                assert not response["truncated"]
                filename = response["json_file"]
                data = json.loads((directory / filename).read_text(encoding="utf-8"))
                assert data["articles"][0]["pmid"] == "31452104"
            else:
                filename = "fixture.json"
                data = {
                    "articles": [
                        {
                            "pmid": "123",
                            "title": "Editorial",
                            "publication_date": "2025 Feb",
                            "keywords": ["AI"],
                        }
                    ]
                }
                (directory / filename).write_text(json.dumps(data), encoding="utf-8")
            files = await call(session, "list_result_files")
            assert filename in files["files"]["recommended"]
            counts = await call(session, "analyze_publication_count", filename=filename)
            assert counts["article_count"] == 1
            keywords = await call(session, "analyze_research_keywords", filename=filename)
            assert keywords["article_count"] == 1
            report = await call(session, "generate_comprehensive_analysis", filename=filename)
            assert report["analysis"]["article_count"] == 1
            if not live:
                assert report["analysis"]["keyword_analysis"]["trends"]["months"] == ["2025-02"]


def test_installed_stdio(tmp_path):
    asyncio.run(asyncio.wait_for(exercise(tmp_path, live=False), timeout=60))


@pytest.mark.skipif(os.getenv("PUBMEARCH_LIVE") != "1", reason="Opt in to contact NCBI")
def test_pubmed_via_stdio(tmp_path):
    asyncio.run(asyncio.wait_for(exercise(tmp_path, live=True), timeout=120))
