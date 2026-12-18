"""Public MCP response schemas and the adapter for existing Python handlers."""

import json
from functools import wraps
from inspect import signature
from typing import Annotated, Generic, Literal, TypeVar

from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ConfigDict, Field, RootModel

MaxResults = Annotated[int, Field(ge=1, le=10_000)]
Limit = Annotated[int, Field(ge=1, le=100)]
Offset = Annotated[int, Field(ge=0)]
Months = Annotated[int, Field(ge=1, le=12)]
Positive = Annotated[int, Field(ge=1)]


class Failure(BaseModel):
    model_config = ConfigDict(extra="allow")
    success: Literal[False]
    error: str = Field(min_length=1)
    error_code: str | None = None


class Success(BaseModel):
    model_config = ConfigDict(strict=True)
    success: Literal[True]


class Search(Success):
    message: str
    json_file: str | None
    txt_file: str | None
    total_hits: int
    article_count: int
    truncated: bool


class FileGroups(BaseModel):
    recommended: list[str]
    alternative: list[str]


class Files(Success):
    files: FileGroups
    count: int
    directory: str
    note: str


class Run(BaseModel):
    run_id: int
    created_utc: str
    kind: Literal["pubmed", "import"]
    source: str
    total_hits: int
    received_count: int
    article_count: int
    new_count: int
    inserted_count: int
    linked_count: int
    duplicate_count: int
    doi_conflicts: int
    fetched_count: int
    truncated: bool


class Saved(Run, Success):
    pass


class History(Success):
    library_count: int
    run_count: int
    runs: list[Run]


class Citation(BaseModel):
    pmid: str
    doi: str
    title: str
    journal: str
    authors: list[str]
    publication_date: str


class Page(Success):
    articles: list[Citation]
    count: int
    offset: int


class Export(Success):
    filename: str | None
    article_count: int
    format: Literal["json", "ris", "bibtex"]


class Counts(BaseModel):
    periods: list[str]
    counts: list[int]
    months_per_period: int
    total_publications: int
    excluded_date_count: int


class Frequency(BaseModel):
    keyword: str
    count: int


class Series(BaseModel):
    keyword: str
    monthly_counts: list[int]


class Trends(BaseModel):
    months: list[str]
    keywords: list[str]
    counts: list[Series]
    excluded_date_count: int


class Keywords(BaseModel):
    top_keywords: list[Frequency]
    keyword_articles: dict[str, list[Citation]]
    trends: Trends | None = None


class FileAnalysis(Success):
    file_analyzed: str
    article_count: int


class KeywordResult(FileAnalysis):
    keyword_analysis: Keywords


class PublicationResult(FileAnalysis):
    publication_counts: Counts


class Analysis(BaseModel):
    file_analyzed: str
    article_count: int
    analysis_timestamp: str
    keyword_analysis: Keywords
    publication_counts: Counts


class Report(Success):
    analysis: Analysis


T = TypeVar("T", bound=Success)


class Response(RootModel[T | Failure], Generic[T]):
    # MCP requires the schema root to be an object, including for union responses.
    model_config = ConfigDict(json_schema_extra={"type": "object"})


def tool(server, success_model: type[Success]):
    """Register an MCP adapter and leave the Python callable returning a dict."""

    def register(handler):
        @wraps(handler)
        async def invoke(*args, **kwargs):
            data = await handler(*args, **kwargs)
            return CallToolResult(
                isError=not data["success"],
                structuredContent=data,
                content=[TextContent(type="text", text=json.dumps(data, ensure_ascii=False))],
            )

        # Preserve the handler's parameters for FastMCP discovery. The SDK validates
        # structuredContent against the annotated result without wrapping it in "result".
        invoke.__signature__ = signature(handler).replace(
            return_annotation=Annotated[CallToolResult, Response[success_model]]
        )
        server.add_tool(invoke)
        return handler

    return register
