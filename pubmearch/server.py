#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
PubMed Analysis MCP Server

This module implements an MCP server for analyzing PubMed search results,
providing tools to identify research hotspots, trends, and publication statistics.

Note:
    - Firstly, always use search_pubmed pubmearch.tool to generate new results.
    - Secondly, for results analysis, always use JSON format files.
"""

import asyncio
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

from mcp.server.fastmcp import FastMCP

from .analyzer import PubMedAnalyzer
from .pubmed_searcher import PubMedSearcher, SearchError, result_stem

logger = logging.getLogger("pubmed-mcp-server")
results_dir = Path(os.getenv("PUBMEARCH_RESULTS_DIR") or Path(__file__).resolve().parent / "results")
analyzer = PubMedAnalyzer(results_dir=results_dir)
pubmearch = FastMCP(
    "PubMed Analyzer",
    instructions="Search PubMed and analyze saved results. Prefer JSON files.",
)


@pubmearch.tool()
async def search_pubmed(
    advanced_search: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    max_results: int = 1000,
    output_filename: Optional[str] = None,
) -> Dict[str, Any]:
    """Search PubMed and save a JSON/TXT pair. Dates are inclusive YYYY/MM/DD.

    Supply either or both publication date bounds. max_results is 1 to 10000.
    If truncated is true, the saved records are only a subset of total_hits.
    """
    try:
        stem = result_stem(output_filename)
        searcher = PubMedSearcher(results_dir=results_dir)
        records = await asyncio.to_thread(
            searcher.search, advanced_search, (start_date, end_date), max_results
        )
        if not records:
            return {"success": False, "error": "No results found for the given criteria.",
                    "total_hits": 0, "article_count": 0, "truncated": False}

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
    except (ValueError, SearchError) as exc:
        return {"success": False, "error": str(exc)}
    except OSError as exc:
        return {"success": False, "error": f"Could not save search results: {exc}"}


@pubmearch.tool()
async def list_result_files() -> Dict[str, Any]:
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

@pubmearch.tool()
async def analyze_research_keywords(filename: str, top_n: int = 20, include_trends: bool = True) -> Dict[str, Any]:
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

@pubmearch.tool()
async def analyze_publication_count(filename: str, months_per_period: int = 3) -> Dict[str, Any]:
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

@pubmearch.tool()
async def generate_comprehensive_analysis(
    filename: str,
    top_keywords: int = 20,
    months_per_period: int = 3
) -> Dict[str, Any]:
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
