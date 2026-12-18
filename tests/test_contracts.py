"""Test the public MCP surface from a separate process, including failure recovery."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from coverage import Coverage
from jsonschema import Draft202012Validator
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# Independent contract: argument names, primitive types, defaults and required fields.
REQUIRED = object()
DATES = {"start_date": ("string", None), "end_date": ("string", None)}
PAGE = {"limit": ("integer", 20), "offset": ("integer", 0)}
SELECTION = {"run_id": ("integer", None), "new_only": ("boolean", False)}
FILE = {"filename": ("string", REQUIRED)}
PERIOD = {"months_per_period": ("integer", 3)}
BOUNDS = {
    "max_results": (1, 10000),
    "limit": (1, 100),
    "offset": (0, None),
    "months_per_period": (1, 12),
    "top_n": (1, None),
    "top_keywords": (1, None),
}
KEY_OUTPUT = {
    "search_pubmed": "article_count",
    "sync_pubmed": "fetched_count",
    "import_results": "inserted_count",
    "library_history": "runs",
    "list_articles": "articles",
    "export_library": "format",
    "list_result_files": "files",
    "analyze_research_keywords": "keyword_analysis",
    "analyze_publication_count": "publication_counts",
    "generate_comprehensive_analysis": "analysis",
}
INPUTS = {
    "search_pubmed": {
        "advanced_search": ("string", REQUIRED),
        **DATES,
        "max_results": ("integer", 1000),
        "output_filename": ("string", None),
    },
    "sync_pubmed": {
        "advanced_search": ("string", None),
        **DATES,
        "max_results": ("integer", 1000),
        "repeat_run_id": ("integer", None),
        "refresh": ("boolean", False),
    },
    "import_results": FILE,
    "library_history": PAGE,
    "list_articles": {**SELECTION, **PAGE},
    "export_library": {"format": ("string", "ris"), **SELECTION},
    "list_result_files": {},
    "analyze_research_keywords": {
        **FILE,
        "top_n": ("integer", 20),
        "include_trends": ("boolean", True),
    },
    "analyze_publication_count": {**FILE, **PERIOD},
    "generate_comprehensive_analysis": {**FILE, **PERIOD, "top_keywords": ("integer", 20)},
}


@asynccontextmanager
async def replay(directory):
    args = [str(Path(__file__).parent / "fixtures" / "stdio_replay.py")]
    if Coverage.current() is not None:
        # MCP supplies a filtered environment. Start coverage in the child explicitly
        # so pytest-cov can combine its data with the in-process tests.
        args = ["-m", "coverage", "run", "--parallel-mode", *args]
    params = StdioServerParameters(
        command=sys.executable,
        args=args,
        env={
            "PUBMEARCH_RESULTS_DIR": str(directory),
            "NCBI_USER_EMAIL": "test@example.org",
            "PUBMEARCH_DB_PATH": str(directory / "test.sqlite3"),
        },
    )
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert len(tools) == len(INPUTS)
            assert {tool.name for tool in tools} == set(INPUTS)
            yield session, {tool.name: tool for tool in tools}


@pytest.fixture(scope="module")
def schemas(tmp_path_factory):
    async def discover():
        async with replay(tmp_path_factory.mktemp("schema")) as (_, tools):
            return tools

    return asyncio.run(asyncio.wait_for(discover(), 60))


@pytest.mark.parametrize("name", INPUTS)
def test_advertised_contract(schemas, name):
    tool = schemas[name]
    schema = tool.inputSchema
    Draft202012Validator.check_schema(schema)
    assert schema["type"] == "object"
    assert set(schema.get("properties", {})) == set(INPUTS[name])
    assert set(schema.get("required", [])) == {
        key for key, (_, default) in INPUTS[name].items() if default is REQUIRED
    }
    for key, (kind, default) in INPUTS[name].items():
        prop = schema["properties"][key]
        types = {item.get("type") for item in prop.get("anyOf", [prop])}
        assert types == ({kind, "null"} if default is None else {kind})
        if default is not REQUIRED:
            assert prop["default"] == default
        if key in BOUNDS:
            assert (prop.get("minimum"), prop.get("maximum")) == BOUNDS[key]
    assert tool.outputSchema and tool.outputSchema["type"] == "object"
    Draft202012Validator.check_schema(tool.outputSchema)
    validator = Draft202012Validator(tool.outputSchema)
    for invalid in ({}, {"success": True}, {"success": False}, {"result": {"success": True}}):
        assert not validator.is_valid(invalid)


async def check_responses(directory):
    async with replay(directory) as (session, tools):

        async def expect(name, **args):
            result = await session.call_tool(name, arguments=args)
            assert not result.isError, result.content
            data = result.structuredContent
            assert data and data["success"] is True
            assert json.loads(result.content[0].text) == data
            validator = Draft202012Validator(tools[name].outputSchema)
            validator.validate(data)
            assert not validator.is_valid({**data, "success": "yes"})
            key = KEY_OUTPUT[name]
            assert not validator.is_valid(
                {field: value for field, value in data.items() if field != key}
            )
            assert not validator.is_valid({**data, key: None})
            return data

        saved = await expect("search_pubmed", advanced_search="six records")
        assert saved["article_count"] == saved["total_hits"] == 6
        filename = saved["json_file"]
        assert filename in (await expect("list_result_files"))["files"]["recommended"]
        sync = await expect("sync_pubmed", advanced_search="six records")
        assert sync["inserted_count"] == 6
        imported = await expect("import_results", filename=filename)
        assert imported["inserted_count"] == 0
        assert (await expect("library_history"))["run_count"] == 2
        assert (await expect("list_articles", run_id=sync["run_id"]))["count"] == 6
        out = await expect("export_library", format="json", run_id=sync["run_id"])
        assert out["article_count"] == 6
        file = out["filename"]
        counts = await expect("analyze_publication_count", filename=file, months_per_period=1)
        assert counts["publication_counts"]["total_publications"] == 4
        keywords = await expect("analyze_research_keywords", filename=file, include_trends=False)
        assert "trends" not in keywords["keyword_analysis"]
        report = await expect("generate_comprehensive_analysis", filename=file)
        assert report["analysis"]["article_count"] == 6
        # This mutant used to pass an unconstrained dict[str, Any] output schema.
        bad = {**saved, "article_count": "six"}
        assert not Draft202012Validator(tools["search_pubmed"].outputSchema).is_valid(bad)


def test_all_success_payloads(tmp_path):
    asyncio.run(asyncio.wait_for(check_responses(tmp_path), 60))


async def check_errors(directory):
    async with replay(directory) as (session, tools):
        for name, args, hint in [
            ("search_pubmed", {"advanced_search": "x", "start_date": "2025/02/30"}, "day"),
            ("search_pubmed", {"advanced_search": "network-failure"}, "ESearch"),
            ("sync_pubmed", {"advanced_search": "all", "max_results": 2}, "max_results"),
            ("sync_pubmed", {"repeat_run_id": 999}, "run_id"),
            ("list_articles", {"new_only": True}, "run_id"),
            ("export_library", {"format": "pdf"}, "ris"),
            ("import_results", {"filename": "missing.txt"}, "JSON"),
            ("analyze_publication_count", {"filename": "missing.json"}, "not found"),
            ("analyze_research_keywords", {"filename": "missing.json"}, "not found"),
            ("generate_comprehensive_analysis", {"filename": "missing.json"}, "not found"),
        ]:
            failure = await session.call_tool(name, arguments=args)
            assert failure.isError is True, (name, failure)
            data = failure.structuredContent
            assert data and data["success"] is False and hint in data["error"]
            assert json.loads(failure.content[0].text) == data
            Draft202012Validator(tools[name].outputSchema).validate(data)

        # SDK validation may report text alone. Verify the error flag and usable feedback.
        for name, args in [
            ("search_pubmed", {}),
            ("search_pubmed", {"advanced_search": "x", "max_results": 0}),
            ("library_history", {"limit": 101}),
            ("list_articles", {"offset": -1}),
        ]:
            result = await session.call_tool(name, arguments=args)
            assert result.isError and result.content[0].text.strip()
        empty = await session.call_tool("search_pubmed", arguments={"advanced_search": "empty"})
        assert not empty.isError and empty.structuredContent["article_count"] == 0
        assert empty.structuredContent["json_file"] is None
        history = await session.call_tool("library_history", arguments={})
        assert not history.isError
        assert (
            history.structuredContent["run_count"]
            == history.structuredContent["library_count"]
            == 0
        )
        assert not list(directory.glob("*.json"))


def test_failures_leave_session_usable(tmp_path):
    asyncio.run(asyncio.wait_for(check_errors(tmp_path), 60))


def test_storage_errors_and_recovery(tmp_path):
    async def exercise():
        directory = tmp_path / "results"
        async with replay(directory) as (session, tools):
            # Simulate unavailable storage without platform-dependent permission changes.
            directory.rmdir()
            directory.touch()
            for name in ("list_result_files", "library_history"):
                reply = await session.call_tool(name, arguments={})
                assert reply.isError
                failure = reply.structuredContent
                assert failure and failure["success"] is False and failure["error"].strip()
                assert json.loads(reply.content[0].text) == failure
                Draft202012Validator(tools[name].outputSchema).validate(failure)

            directory.unlink()
            listing = await session.call_tool("list_result_files", arguments={})
            assert not listing.isError and listing.structuredContent["count"] == 0
            history = await session.call_tool("library_history", arguments={})
            assert not history.isError and history.structuredContent["library_count"] == 0

    asyncio.run(asyncio.wait_for(exercise(), 60))


CASES = [
    json.loads(line)
    for line in (Path(__file__).parent / "fixtures" / "agent_tasks.jsonl")
    .read_text(encoding="utf-8")
    .splitlines()
]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_reference_trace(case, tmp_path):
    """Keep the evaluation labels executable. A separate model run is required to score an agent."""

    async def trace():
        async with replay(tmp_path) as (session, tools):
            context = {}
            for step in case["steps"]:
                args = {
                    key: context[value[1:]]
                    if isinstance(value, str) and value.startswith("$")
                    else value
                    for key, value in step["args"].items()
                }
                tool = tools[step["tool"]]
                Draft202012Validator(tool.inputSchema).validate(args)
                result = await session.call_tool(tool.name, arguments=args)
                assert result.isError == (step["expect"].get("success") is False)
                data = result.structuredContent
                Draft202012Validator(tool.outputSchema).validate(data)
                for field, expected in step["expect"].items():
                    value = data
                    for component in field.split("."):
                        value = value[component]
                    assert value == expected
                context.update(data)

    asyncio.run(asyncio.wait_for(trace(), 60))
