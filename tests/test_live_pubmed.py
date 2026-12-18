"""Opt-in end-to-end test against a small fixed set of public PubMed citations."""

import asyncio
import json
import os
import shutil
from pathlib import Path

import bibtexparser
import pytest
import rispy
from jsonschema import Draft202012Validator
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED = json.loads(
    (Path(__file__).parent / "fixtures" / "expected.json").read_text(encoding="utf-8")
)
QUERY = " OR ".join(f"{pmid}[PMID]" for pmid in EXPECTED)


async def exercise(directory):
    command = shutil.which("pubmearch_mcp")
    assert command, "Install pubmearch with its test dependencies first"
    env = {
        "PUBMEARCH_RESULTS_DIR": str(directory),
        "PUBMEARCH_DB_PATH": str(directory / "live.sqlite3"),
        "NCBI_USER_EMAIL": os.environ["NCBI_USER_EMAIL"],
    }
    params = StdioServerParameters(command=command, env=env)
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            schemas = {t.name: t.outputSchema for t in (await session.list_tools()).tools}

            async def call(name, **args):
                reply = await session.call_tool(name, arguments=args)
                assert not reply.isError, reply.content
                result = reply.structuredContent
                Draft202012Validator(schemas[name]).validate(result)
                assert result["success"] is True
                return result

            n = len(EXPECTED)
            query = {"advanced_search": QUERY, "max_results": n}
            search = await call("search_pubmed", **query)
            assert search["total_hits"] == search["article_count"] == n
            assert search["truncated"] is False
            source = directory / search["json_file"]
            rows = json.loads(source.read_text(encoding="utf-8"))["articles"]
            assert len(rows) == n and {r["pmid"] for r in rows} == set(EXPECTED)
            for row in rows:
                assert row["doi"].lower() == EXPECTED[row["pmid"]]["doi"]
                assert row["title"] and row["authors"]

            first = await call("sync_pubmed", **query)
            assert first["fetched_count"] == first["new_count"] == first["inserted_count"] == n
            repeated = await call("sync_pubmed", repeat_run_id=first["run_id"], max_results=n)
            assert repeated["article_count"] == n
            assert (
                repeated["fetched_count"]
                == repeated["new_count"]
                == repeated["inserted_count"]
                == 0
            )
            imported = await call("import_results", filename=source.name)
            assert imported["inserted_count"] == 0
            history = await call("library_history")
            assert history["library_count"] == n and history["run_count"] == 3

            async def export(format):
                result = await call("export_library", run_id=first["run_id"], format=format)
                assert result["article_count"] == n
                return directory / result["filename"]

            snapshot = await export("json")
            report = await call(
                "generate_comprehensive_analysis", filename=snapshot.name, months_per_period=12
            )
            analysis = report["analysis"]
            counts = analysis["publication_counts"]
            assert analysis["article_count"] == n
            assert counts["total_publications"] == sum(counts["counts"]) == n
            assert counts["excluded_date_count"] == 0
            assert analysis["keyword_analysis"]["top_keywords"]

            ris = rispy.loads((await export("ris")).read_text(encoding="utf-8"))
            bib = bibtexparser.loads((await export("bibtex")).read_text(encoding="utf-8")).entries
            assert len(ris) == len(bib) == n
            assert {item["accession_number"] for item in ris} == set(EXPECTED)
            assert {item["pmid"] for item in bib} == set(EXPECTED)


@pytest.mark.skipif(os.getenv("PUBMEARCH_LIVE") != "1", reason="Opt in to contact NCBI")
def test_six_pubmed_records_over_stdio(tmp_path):
    asyncio.run(asyncio.wait_for(exercise(tmp_path), timeout=180))
