#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
PubMed Analysis MCP Server

This module implements an MCP server for analyzing PubMed search results,
providing tools to identify research hotspots, trends, and publication statistics.

Use sync_pubmed for durable tracking and search_pubmed for standalone files.
"""

import asyncio
import logging
import os
import sqlite3
from pathlib import Path
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

from . import citations, contracts
from .analyzer import PubMedAnalyzer
from .library import Library
from .pubmed_searcher import PubMedSearcher, SearchError, build_query, result_stem

logger = logging.getLogger("pubmed-mcp-server")
results_dir = Path(os.getenv("PUBMEARCH_RESULTS_DIR") or Path(__file__).resolve().parent / "results")
analyzer = PubMedAnalyzer(results_dir=results_dir)
pubmearch = FastMCP(
    "PubMed Analyzer",
    instructions="Use sync_pubmed to track a query. Export JSON for analysis or RIS for Zotero.",
)


def _library():
    default = results_dir if os.getenv("PUBMEARCH_RESULTS_DIR") else Path.home() / ".pubmearch"
    return Library(Path(os.getenv("PUBMEARCH_DB_PATH") or default / "library.sqlite3"))


async def _library_call(operation):
    try:
        result = await asyncio.to_thread(operation)
        return {"success": True, **result}
    except SearchError as exc:
        return exc.as_failure()
    except (ValueError, OSError, sqlite3.Error) as exc:
        return {"success": False, "error": str(exc)}


@contracts.tool(pubmearch, contracts.Saved)
async def sync_pubmed(
    advanced_search: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    max_results: contracts.MaxResults = 1000,
    repeat_run_id: int | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Sync a complete PubMed query or repeat a previous run including its date filters.

    Provide either advanced_search (optional YYYY/MM/DD bounds) or repeat_run_id.
    max_results (1-10000) is a safety limit. Exceeding it saves nothing.
    Fetch only missing PMIDs unless refresh is true. new_count is first seen for
    this query and inserted_count is first added to the library. Keep the run_id.
    """
    def sync():
        library = _library()
        if repeat_run_id is not None:
            if any(x is not None for x in (advanced_search, start_date, end_date)):
                raise ValueError("Use repeat_run_id alone or supply a new query with dates")
            term = library.repeat_term(repeat_run_id)
        else:
            term = build_query(advanced_search or "", (start_date, end_date))
        searcher = PubMedSearcher(results_dir=results_dir)
        return library.sync(searcher, term, max_results, refresh)

    return await _library_call(sync)


@contracts.tool(pubmearch, contracts.Saved)
async def import_results(filename: str) -> dict[str, Any]:
    """Import a Pubmearch JSON or PubMed Citation manager .nbib file by name.

    Offline imports only cover the supplied file. They are not repeatable PubMed queries.
    Use export_library with the returned run_id for JSON analysis or citation export.
    """
    def load():
        path = (results_dir / filename).resolve()
        if (path.parent != results_dir.resolve() or path.name != filename
                or path.suffix.lower() not in {".json", ".nbib"}):
            raise ValueError("Choose a JSON or NBIB file name in the results directory")
        if path.suffix.lower() == ".nbib":
            return _library().import_nbib(path)
        return _library().import_json(path)

    return await _library_call(load)


@contracts.tool(pubmearch, contracts.History)
async def library_history(limit: contracts.Limit = 20, offset: contracts.Offset = 0) -> dict[str, Any]:
    """List successful syncs and imports newest first, with queries, UTC times and counts."""
    return await _library_call(lambda: _library().history(limit, offset))


@contracts.tool(pubmearch, contracts.Page)
async def list_articles(
    run_id: int | None = None, new_only: bool = False, limit: contracts.Limit = 20, offset: contracts.Offset = 0
) -> dict[str, Any]:
    """Browse library citations or a run snapshot. new_only needs run_id. Limit 1-100."""
    def browse():
        records = _library().records(run_id, new_only, limit, offset)
        fields = ("pmid", "doi", "title", "authors", "journal", "publication_date")
        rows = [{k: row.get(k, [] if k == "authors" else "") for k in fields} for row in records]
        return {"articles": rows, "count": len(rows), "offset": offset}

    return await _library_call(browse)


@contracts.tool(pubmearch, contracts.Export)
async def export_library(
    format: str = "ris", run_id: int | None = None, new_only: bool = False
) -> dict[str, Any]:
    """Save ris or bibtex for Zotero, or json for analysis. Default is the whole library.

    Use run_id for that run's snapshot. new_only selects first hits for that query
    or newly inserted imports. Empty selections return count zero and no file.
    """
    return await _library_call(lambda: citations.export(
        _library(), results_dir, format.lower(), run_id, new_only
    ))


@contracts.tool(pubmearch, contracts.Search)
async def search_pubmed(
    advanced_search: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    max_results: contracts.MaxResults = 1000,
    output_filename: Optional[str] = None,
) -> dict[str, Any]:
    """Search PubMed and save a JSON/TXT pair. Dates are inclusive YYYY/MM/DD.

    Supply either or both publication date bounds. max_results is 1 to 10000.
    If truncated is true, the saved records are only a subset of total_hits.
    An empty search succeeds with zero articles, null file names and no files.
    """
    try:
        stem = result_stem(output_filename)
        searcher = PubMedSearcher(results_dir=results_dir)
        records = await asyncio.to_thread(
            searcher.search, advanced_search, (start_date, end_date), max_results
        )
        if not records:
            return {
                "success": True,
                "message": "No results found for the given criteria.",
                "total_hits": 0,
                "article_count": 0,
                "truncated": False,
                "json_file": None,
                "txt_file": None,
            }

        json_path = searcher.export_to_json(
            records, f"{stem}.json", total_hits=searcher.total_hits
        )
        txt_path = searcher.export_to_txt(records, f"{stem}.txt")
        return {
            "success": True,
            "message": f"Saved {len(records)} of {searcher.total_hits} PubMed results.",
            "json_file": os.path.basename(json_path),
            "txt_file": os.path.basename(txt_path),
            "note": "JSON files are recommended for AI model analysis.",
            "article_count": len(records),
            "total_hits": searcher.total_hits,
            "truncated": len(records) < searcher.total_hits,
        }
    except SearchError as exc:
        return exc.as_failure()
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    except OSError as exc:
        return {"success": False, "error": f"Could not save search results: {exc}"}


@contracts.tool(pubmearch, contracts.Files)
async def list_result_files() -> dict[str, Any]:
    """Lists all available PubMed result files.

    Two types of files are returned:
    - JSON files (recommended): structured data, suitable for AI model analysis
    - TXT files (alternative): plain text format, for backward compatibility
    """
    try:
        logger.info(f"Listing result files in: {results_dir}")
        
        results_dir.mkdir(parents=True, exist_ok=True)
        # Get JSON and TXT files separately
        json_files = [f for f in os.listdir(results_dir) if f.endswith('.json')]
        txt_files = [f for f in os.listdir(results_dir) if f.endswith('.txt')]
        
        return {
            "success": True,
            "files": {
                "recommended": json_files,  # JSON files (recommended)
                "alternative": txt_files    # TXT files (alternative)
            },
            "count": len(json_files) + len(txt_files),
            "directory": str(results_dir),
            "note": "Always use JSON files first."
        }
    except Exception as e:
        logger.error(f"Error in list_result_files: {str(e)}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "directory": str(results_dir)
        }

@contracts.tool(pubmearch, contracts.KeywordResult)
async def analyze_research_keywords(filename: str, top_n: contracts.Positive = 20, include_trends: bool = True) -> dict[str, Any]:
    """Analyze the research hotspots and trends in PubMed result files according keywords.
    
    Note: It is recommended to use JSON format files for better analysis results.
    
    Args:
        filename: File name of results. (.json format is recommended)
        top_n: Return the top n hot keywords.
        include_trends: Boolean value to determine whether to include trends analysis. Default is True.
    """
    try:
        filepath = os.path.join(results_dir, filename)
        logger.info(f"Analyzing research keywords from file: {filepath}")
        
        # Check if the file exists
        if not os.path.exists(filepath):
            logger.error(f"File not found: {filepath}")
            # JSON first
            json_files = [f for f in os.listdir(results_dir) if f.endswith('.json')]
            txt_files = [f for f in os.listdir(results_dir) if f.endswith('.txt')]
            return {
                "success": False,
                "error": f"File not found: {filepath}",
                "available_files": {
                    "recommended": json_files,
                    "alternative": txt_files
                },
                "note": "Always use JSON files first."
            }
        
        # Parse the result file
        articles = analyzer.parse_results_file(filepath)
        
        if not articles:
            logger.warning(f"No articles found in file: {filepath}")
            return {
                "success": False,
                "error": "No articles found in the file."
            }
        
        # Analyze keywords
        analysis_results = analyzer.analyze_research_keywords(articles, top_n, include_trends)
        
        return {
            "success": True,
            "file_analyzed": filename,
            "article_count": len(articles),
            "keyword_analysis": analysis_results
        }
        
    except Exception as e:
        logger.error(f"Error in analyze_research_keywords: {str(e)}", exc_info=True)
        return {
            "success": False,
            "error": str(e)
        }

@contracts.tool(pubmearch, contracts.PublicationResult)
async def analyze_publication_count(filename: str, months_per_period: contracts.Months = 3) -> dict[str, Any]:
    """Analyze publication counts over time from a PubMed results file.
    
    Note: It is recommended to use JSON format files for better analysis results.
    
    Args:
        filename: File name of results. (.json format is recommended)
        months_per_period: Number of months per analysis period
    """
    try:
        filepath = os.path.join(results_dir, filename)
        logger.info(f"Analyzing publication counts from file: {filepath}")
        
        # Check if the file exists
        if not os.path.exists(filepath):
            logger.error(f"File not found: {filepath}")
            json_files = [f for f in os.listdir(results_dir) if f.endswith('.json')]
            txt_files = [f for f in os.listdir(results_dir) if f.endswith('.txt')]
            return {
                "success": False,
                "error": f"File not found: {filepath}",
                "available_files": {
                    "recommended": json_files,
                    "alternative": txt_files
                },
                "note": "Always use JSON files first."
            }
        
        # Parse the result file
        articles = analyzer.parse_results_file(filepath)
        
        if not articles:
            logger.warning(f"No articles found in file: {filepath}")
            return {
                "success": False,
                "error": "No articles found in the file."
            }
        
        # Analyze publication counts
        pub_counts = analyzer.analyze_publication_count(articles, months_per_period)
        
        return {
            "success": True,
            "file_analyzed": filename,
            "article_count": len(articles),
            "publication_counts": pub_counts
        }
        
    except Exception as e:
        logger.error(f"Error in analyze_publication_count: {str(e)}", exc_info=True)
        return {
            "success": False,
            "error": str(e)
        }

@contracts.tool(pubmearch, contracts.Report)
async def generate_comprehensive_analysis(
    filename: str,
    top_keywords: contracts.Positive = 20,
    months_per_period: contracts.Months = 3
) -> dict[str, Any]:
    """Generate a comprehensive analysis of a PubMed results file.
    
    Note: It is recommended to use JSON format files for better analysis results.
    
    Args:
        filename: File name of results. (.json format is recommended)
        top_keywords: Number of top keywords to analyze
        months_per_period: Number of months per analysis period
    """
    try:
        filepath = os.path.join(results_dir, filename)
        logger.info(f"Generating comprehensive analysis from file: {filepath}")
        
        # Check if the file exists
        if not os.path.exists(filepath):
            logger.error(f"File not found: {filepath}")
            json_files = [f for f in os.listdir(results_dir) if f.endswith('.json')]
            txt_files = [f for f in os.listdir(results_dir) if f.endswith('.txt')]
            return {
                "success": False,
                "error": f"File not found: {filepath}",
                "available_files": {
                    "recommended": json_files,
                    "alternative": txt_files
                },
                "note": "Always use JSON files first."
            }
        
        # Generate comprehensive analysis directly
        results = analyzer.generate_comprehensive_analysis(
            filepath,
            top_keywords=top_keywords,
            months_per_period=months_per_period
        )
        
        if "error" in results:
            logger.error(f"Error in analysis: {results['error']}")
            return {
                "success": False,
                "error": results["error"]
            }
        
        logger.info("Comprehensive analysis completed successfully")
        return {
            "success": True,
            "analysis": results
        }
        
    except Exception as e:
        logger.error(f"Error in generate_comprehensive_analysis: {str(e)}", exc_info=True)
        return {
            "success": False,
            "error": str(e)
        }


def main() -> None:
    """Entry point for both pubmearch_mcp and python -m pubmearch.server."""
    results_dir.mkdir(parents=True, exist_ok=True)
    pubmearch.run()


if __name__ == "__main__":
    main()
