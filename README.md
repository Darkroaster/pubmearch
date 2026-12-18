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

## 工具 / Tools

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

## v0.2.0 统计口径 / Interpreting results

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
```

## 许可证 / License

[MIT](LICENSE)
