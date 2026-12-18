# Pubmearch 工具与测试参考 / Tool reference and tests

[中文快速开始](../README.md) · [English quick start](../README.en.md)

## 启动与配置 / Running the server

检索需要设置 `NCBI_USER_EMAIL`。如有 [NCBI API key](https://www.ncbi.nlm.nih.gov/account/)，可通过 `NCBI_USER_API_KEY` 提供。
Set a contact email for NCBI searches. An API key is optional. Keep credentials out of version control.

如果使用 [uv](https://github.com/astral-sh/uv)，也可在仓库根目录运行 `uv run python -m pubmearch.server`。现有的 `uv run --directory <project-root> -m pubmearch.server` 配置仍可使用。
For uv users, the existing module-based launch command remains available.

也可用 `python -m pubmearch.server` 启动。未指定 `PUBMEARCH_RESULTS_DIR` 时继续使用包内的 `pubmearch/results`。建议将结果放在虚拟环境外的可写目录。
The module entry point still works. Set a writable directory outside the virtual environment to retain results across reinstalls. The default remains the package's `results` directory.

<a id="offline"></a>

## 联网诊断与离线导入 / Network diagnostics and offline import

能列出工具只说明客户端能连接服务。请在实际启动 MCP 的环境里用 `31452104[PMID]` 验证检索。若宿主明确禁用联网（`CODEX_SANDBOX_NETWORK_DISABLED=1`），检索和同步会在请求前返回 `network_disabled`。此时无需重试或更换 API key。

Listing tools checks the MCP connection. Verify NCBI access separately with a known PMID. For search and sync failures, check the stage (`ESearch` or `EFetch`) and optional `error_code`. For example, `dns_error` indicates name resolution failure, `tls_error` a TLS issue and `rate_limited` an HTTP 429. A failure gives no hit count.

1. 用能访问 [PubMed](https://pubmed.ncbi.nlm.nih.gov/) 的浏览器运行同一检索式，保留出版日期限制。检查页面警告，通配符前至少要有 4 个字符，例如用 `LLM[tiab] OR LLMs[tiab]`。Run the same query with its publication date limits and check warnings.
2. 通过 **Send to → Citation Manager → All results → Create file** 将文件保存到 `PUBMEARCH_RESULTS_DIR`，例如 `papers.nbib`。Save the [PubMed export](https://pubmed.ncbi.nlm.nih.gov/help/#citation-management-software) in the configured results directory.
3. 调用 `import_results`，传入 `{"filename":"papers.nbib"}`。对比网页命中数和 `received_count`，检查去重后的 `article_count`。Compare the received record count with the website. Counts describe only the supplied file, which may be a selection.
4. 调用 `export_library`，传入 `{"format":"json","run_id":1}`，将 1 换成上一步返回的编号。Use the returned run ID. Choose `ris` for Zotero or `json` for analysis.

导入无需联网，不更新检索式的追踪记录。JSON 中 `publication_date` 对应 DP，`electronic_date` 对应 DEP。后者通常为 YYYYMMDD，缺失时留空。Imports cannot be repeated as live queries. Publication and electronic dates may differ.

## 文献库 / Local library

一次性检索继续使用 `search_pubmed`。只有 `sync_pubmed` 和 `import_results` 会把文献写入本地 SQLite 数据库。已有 JSON 文件不会自动导入。
Use `search_pubmed` for standalone files, `sync_pubmed` to track a query, or `import_results` to ingest an existing JSON or PubMed NBIB file. No background jobs run.

| MCP 工具 / Tool | 用法 / Usage |
| --- | --- |
| `sync_pubmed` | 提供 `advanced_search` 和可选日期，或单独提供 `repeat_run_id` 重跑检索。Use `refresh=true` to refetch cached metadata. |
| `import_results` | 输入结果目录内的文件名 `filename`。Imports Pubmearch JSON (including v0.2.0) or PubMed Citation Manager .nbib offline. |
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

## 工具响应 / Tool responses

本版需要 Python 3.10+、MCP Python SDK 1.25 至 1.x 和 Pydantic 2.11 至 2.x。升级后重新安装项目以更新依赖。原有 10 个工具的名称和默认参数保持不变。
Reinstall the package when upgrading. Each tool advertises input and output JSON Schemas. Pubmearch tests annotated `CallToolResult` responses against MCP SDK 1.25.0 and the latest compatible 1.x release.

| 场景 / Case | 客户端处理 / Client behavior |
| --- | --- |
| 成功 / Success | 读取 `structuredContent` 中的 `success=true` 和工具字段。The same object is serialized as JSON in the first text block. |
| 空检索 / Zero hits | `search_pubmed` 返回 `isError=false`、`success=true`、`article_count=0`。两个文件名为 null，不生成文件。Check the count before opening a file. |
| 工具执行失败 / Execution failure | `isError=true`。可预期的业务错误同时保留 `success=false`、`error`。Check the MCP error flag before reading output fields. |
| 参数不符合 Schema / Invalid arguments | SDK 可能在执行前拒绝请求，此时可只有错误文本。Read the first text block if structured content is absent. |

## 测试 / Tests

在项目根目录激活虚拟环境后安装测试依赖。默认测试无需 NCBI 邮箱或密钥，包含已安装的 stdio 命令、10 个 MCP 工具的契约检查，以及 [6 条固定 XML 样本](../tests/fixtures/README.md) 的解析与统计回归。
Run the commands below from the repository root with the virtual environment active. The default suite runs offline. The test-only replay server replaces NCBI transport and keeps the actual MCP, parsing, database and export code.

```bash
python -m pip install -e ".[test]"
python -m pytest -q
```

如需联网验收，先在当前进程环境中设置 `NCBI_USER_EMAIL` 和 `PUBMEARCH_LIVE=1`。六篇用例检查真实检索、同步与去重、年度统计，并读回 RIS 和 BibTeX 校验 PMID。其余两个联网用例使用单篇 PMID 31452104。
Live tests require both environment variables above. They use temporary databases and output directories. The citation round trip uses independent file parsers.

```bash
python -m pytest -q tests/test_live_pubmed.py tests/test_mcp.py
```

### 覆盖率和本地基准 / Coverage and benchmark

```bash
python -m pytest -q --cov --cov-report=term-missing --cov-report=xml
python benchmarks/library_sync.py
```

CI 在 Linux 和 Windows 上运行离线测试，并保留 Linux Python 3.13 的 `coverage.xml`。覆盖率合并计算语句和分支。基准默认生成 10,000 条模拟文献，使用临时 SQLite 库，分别测量首次和重复同步。
The benchmark reports elapsed time, peak Python allocations from tracemalloc and database size. It excludes NCBI latency and does not measure process RSS. Compare runs on the same machine.

[7 个中文任务](../tests/fixtures/agent_tasks.jsonl) 附带参考工具调用和评分标准。离线测试检查参考步骤能否执行，尚未评估模型选工具或回答问题的能力。
Each case uses an empty library. `$run_id` and `$json_file` refer to prior tool outputs in that case. The special terms `empty` and `network-failure` apply only to the replay server.

### 验证 Zotero 导入 / Zotero import

在 ARM64 Linux 上用以下命令启动隔离的 Zotero 翻译服务。等服务启动后，在另一个终端运行测试。结束后用 Ctrl+C 停止容器。
Run the pinned translation server on ARM64 Linux, then use a second shell for pytest. The tests send only the six local fixture citations to the loopback address. They do not write to a Zotero desktop library.

```bash
docker run --rm -p 127.0.0.1:1969:1969 zotero/translation-server@sha256:a80abfaaab0d84c8cc4b0ef79e4fde94b391420ee3a1e69d680fc89a18bff115
PUBMEARCH_ZOTERO=1 python -m pytest -q tests/test_zotero.py
```
