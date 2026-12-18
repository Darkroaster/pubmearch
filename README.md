# Pubmearch · PubMed Analysis MCP Server

通过 MCP 检索 PubMed，保存文献并分析关键词和发文趋势。支持 Python 3.10+ 和 stdio。
Search PubMed, save results, and analyze keyword and publication trends over MCP stdio. Requires Python 3.10+.

## 安装与运行 / Install and run

在项目根目录运行以下命令。Run from the repository root.

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux: source .venv/bin/activate
python -m pip install -e .
```

检索需要设置 `NCBI_USER_EMAIL`。如有 [NCBI API key](https://www.ncbi.nlm.nih.gov/account/)，可通过 `NCBI_USER_API_KEY` 提供。
Set a contact email for NCBI searches. An API key is optional. Keep credentials out of version control.

如果使用 [uv](https://github.com/astral-sh/uv)，也可在仓库根目录运行 `uv run python -m pubmearch.server`。现有的 `uv run --directory <project-root> -m pubmearch.server` 配置仍可使用。
For uv users, the existing module-based launch command remains available.

在 MCP 客户端中使用已安装的 `pubmearch_mcp`。下例是 Windows 配置，请替换为实际路径与邮箱。
Use absolute paths and your own address. On macOS/Linux the executable is `.venv/bin/pubmearch_mcp`.

```json
{
  "mcpServers": {
    "pubmearch": {
      "command": "C:/projects/pubmearch/.venv/Scripts/pubmearch_mcp.exe",
      "env": {
        "NCBI_USER_EMAIL": "researcher@example.org",
        "PUBMEARCH_RESULTS_DIR": "C:/projects/pubmearch/results"
      }
    }
  }
}
```

也可用 `python -m pubmearch.server` 启动。未指定 `PUBMEARCH_RESULTS_DIR` 时继续使用包内的 `pubmearch/results`。建议将结果放在虚拟环境外的可写目录。
The module entry point still works. Set a writable directory outside the virtual environment to retain results across reinstalls. The default remains the package's `results` directory.

## v0.3.0 文献库 / Local library

一次性检索继续使用 `search_pubmed`。只有 `sync_pubmed` 和 `import_results` 会把文献写入本地 SQLite 数据库。已有 JSON 文件不会自动导入。
Use `search_pubmed` for standalone files, `sync_pubmed` to track a query, or `import_results` to ingest an existing JSON file. No background jobs run.

| MCP 工具 / Tool | 用法 / Usage |
| --- | --- |
| `sync_pubmed` | 提供 `advanced_search` 和可选日期，或单独提供 `repeat_run_id` 重跑检索。Use `refresh=true` to refetch cached metadata. |
| `import_results` | 输入结果目录内的 JSON 文件名 `filename`。Imports v0.2.0 JSON without contacting NCBI. |
| `library_history` | 最近的成功记录、检索式或文件名、UTC 时间和计数。Returns run IDs and library size. |
| `list_articles` | 浏览全库或指定 `run_id` 的文献。Browse citation metadata with `limit` (1–100) and `offset`, also available on history. |
| `export_library` | `format` 可选 `ris`（默认）、`bibtex`、`json`。Save the library or a run snapshot. An empty selection returns a null filename. |

### 从追踪课题到导入 Zotero / Example workflow

1. 首次运行 `sync_pubmed`，例如 `{"advanced_search":"prostate cancer[Title] AND single cell[Title/Abstract]","start_date":"2025/01/01","max_results":2000}`。记录返回的 `run_id`。
2. 日后运行 `sync_pubmed`，例如 `{"repeat_run_id":1,"max_results":2000}`。日期和检索式沿用原记录，每次调用的 `max_results` 独立设置。
3. 用本轮返回的新编号调用 `export_library`，例如 `{"run_id":2,"new_only":true,"format":"ris"}`。在 Zotero 中使用“文件 → 导入”选择生成的文件。旧版 JSON 只有作者显示名时，保留原名，不推断姓和名。
4. 若需分析本轮全部命中，使用 `{"run_id":2,"format":"json"}`，将返回的 `filename` 传给 `generate_comprehensive_analysis`。

Use the actual run IDs from your responses. Repeat a PubMed run, export only its new citations as RIS or BibTeX, then import the file in Zotero. For the built-in analyses, export JSON. A run keeps its original metadata snapshot even after later updates.

### 计数与边界 / Counts and limits

- 每次同步重新获取完整 PMID 列表，仅下载未缓存的记录。这样能捕获本次命中、但出版日期较早的论文。默认上限 1,000，最多 10,000。超过上限请缩小查询或分时间段检索。失败的同步不会提交部分结果。[NCBI ESearch limits](https://www.ncbi.nlm.nih.gov/sites/books/NBK25499/) apply. Sync requires a complete ID list.
- `new_count` 是该完整检索式历次运行中首次出现的篇数。另一检索式可能已缓存相同 PMID。导入文件时，新增按全库计算。`new_only=true` 需指定 `run_id`，适用于浏览和导出。Query-specific first appearances can differ from `inserted_count` (new library entries) and `fetched_count` (downloaded records).
- PMID 优先。缺失时使用规范化 DOI，只有明确对应才合并。不同 PMID 共用 DOI 时保留各条记录并报告 `doi_conflicts`。若仅有 DOI 且匹配多个 PMID，或两种标识符都缺失，整次导入回滚。Different PMIDs are never merged solely on title or DOI.
- `library_history` 保留导入文件的截断标记。全库包含历史记录，不随某次检索取消命中而删除。Use a specific `run_id` for that search's membership. The whole library accumulates records across runs.
- 已设置 `PUBMEARCH_RESULTS_DIR` 时，数据库默认位于该目录下的 `library.sqlite3`，否则位于 `~/.pubmearch/library.sqlite3`。可使用 `PUBMEARCH_DB_PATH` 单独指定数据库文件。数据库包含检索式和摘要，请保存在受控目录中。Use a dedicated database file and back it up with the server stopped.

## 检索与分析 / Search and analysis

| 工具 / Tool | 参数与用途 / Parameters and behavior |
| --- | --- |
| `search_pubmed` | `advanced_search` 必填。可选 `start_date`、`end_date`、`max_results`（默认 1000，范围 1–10000）、`output_filename`（文件名前缀）。Save a unique JSON/TXT pair per query. |
| `list_result_files` | 列出结果文件。List saved JSON and TXT files. |
| `analyze_research_keywords` | `filename`、`top_n=20`、`include_trends=true`。Count keyword occurrences and show monthly changes. |
| `analyze_publication_count` | `filename`、`months_per_period=3`（1–12）。Group publication counts within each calendar year. |
| `generate_comprehensive_analysis` | `filename`、`top_keywords=20`、`months_per_period=3`。Combine both analyses. |

### 示例 / Example

> 用 `(Prostatic Neoplasms[MeSH Terms]) AND (Immunotherapy[MeSH Terms])` 检索 2025 年的论文，最多保存 150 篇。先报告总命中数和实际保存数，再用返回的 JSON 文件按月统计发文量，并说明有多少篇无法按月归类。

```json
{
  "advanced_search": "(Prostatic Neoplasms[MeSH Terms]) AND (Immunotherapy[MeSH Terms])",
  "start_date": "2025/01/01",
  "end_date": "2025/12/31",
  "max_results": 150
}
```

将检索返回的 `json_file` 作为后续工具的 `filename`。Use the returned JSON file name as input to analysis tools.

## 统计口径 / Interpreting results

- 起止日期均包含当天，可只填一端。使用 `YYYY/MM/DD`，缺失的起点或终点分别补为 1000/01/01 或 3000/12/31。Publication date bounds are inclusive and individually optional.
- `total_hits` 是总命中数，`article_count` 是实际保存数。`truncated=true` 表示达到了数量上限，分析只代表保存的子集。A capped search is a subset. Check these fields in the tool response or JSON metadata before interpreting trends.
- 批次下载失败、篇数不足、缺少 PMID 或 PMID 重复时，检索报错，整次检索不导出。仅解析 PubMed 期刊论文记录，含图书条目的批次可能无法完成。A failed or incomplete batch aborts the search before export. Book records are not supported.
- 统计使用期刊卷期的出版日期。仅有年份或同年月份区间的文献计入年度统计，月度、季度等统计会排除这类记录。`excluded_date_count` 报告无法归入当前时间段的篇数。Year-only and same-year month ranges count only toward annual totals. Unknown dates are excluded. Only observed periods appear.
- 关键词仍合并 MeSH 和作者关键词，按出现次数统计。无有效日期的论文仍参与总体词频计算。Keyword counts combine MeSH and author keywords and may count a term twice in one paper. They are not normalized by publication volume.

## 测试 / Tests

激活虚拟环境后安装测试依赖。The default suite runs offline and starts an installed MCP server as a subprocess.

```bash
python -m pip install -e ".[test]"
python -m pytest -q
```

如需联网验证，先设置 `NCBI_USER_EMAIL` 与 `PUBMEARCH_LIVE=1`，再运行下列命令。该用例通过 MCP 查询一篇指定论文并核对 PMID。
To opt into the live check, set both variables above. It requests PMID 31452104 and verifies the saved record.

```bash
python -m pytest -q tests/test_mcp.py::test_pubmed_via_stdio
python -m pytest -q tests/test_mcp.py::test_live_sync_via_stdio
```

## 许可证 / License

[MIT](LICENSE)
