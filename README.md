# Pubmearch

Pubmearch 是一个本地 MCP 服务，让你在 AI 助手里检索 PubMed、跟踪新论文、分析发文趋势。

[English](README.en.md) · [工具参数与测试](docs/reference.md) · [MIT](LICENSE)

## 特性

- **检索文献** 按 PubMed 检索式和出版日期筛选，保存为 JSON 和 TXT。
- **跟踪课题** 重跑检索式，将新增论文导出为 RIS 或 BibTeX，方便导入 Zotero。
- **分析趋势** 按月、季度或年份统计发文量，查看 MeSH 主题词和作者关键词的变化。

## 原理

AI 助手通过 Pubmearch 向 NCBI 发送检索式。**单次检索**把结果保存为文件，**同步**把文献和检索记录写入本地 SQLite 数据库。

每次手动同步时，Pubmearch 会核对所有命中文献的编号（PMID），默认只下载本地缺少的记录。即使论文发表较早，只要最近才被 PubMed 收录，也能被这次同步发现。

## 快速开始

需要 Python 3.10+ 和支持本地 stdio 的 MCP 客户端。

**1. 安装 Pubmearch**

从[发布页](https://github.com/Darkroaster/pubmearch/releases/latest)下载 `Source code (zip)` 并解压。进入包含 `pyproject.toml` 的目录，按系统选择一组命令。

Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

**2. 配置 MCP 客户端**

如果客户端使用 `mcpServers`，请按下例添加 `pubmearch`，将邮箱和两个路径换成自己的。请使用绝对路径，确保结果目录可写。macOS / Linux 的启动程序在项目下的 `.venv/bin/pubmearch_mcp`。

```json
{
  "mcpServers": {
    "pubmearch": {
      "command": "C:/projects/pubmearch/.venv/Scripts/pubmearch_mcp.exe",
      "env": {
        "NCBI_USER_EMAIL": "you@example.org",
        "PUBMEARCH_RESULTS_DIR": "C:/PubMed/results"
      }
    }
  }
}
```

**3. 验证连接**

保存配置、重启客户端后，向 AI 助手发送以下请求。

> 请用 Pubmearch 检索 `31452104[PMID]`，告诉我论文标题和保存的文件名。

预期命中 1 篇，结果目录里会新增一个 JSON 文件和一个 TXT 文件。

## 个性化调试

| 想做什么 | 怎么做 |
| --- | --- |
| 跟踪自己的课题 | 请助手同步 2025 年以来前列腺癌单细胞测序的论文。记下 `run_id`，下次用它重跑，只把新增论文导出为 RIS。 |
| 限制检索篇数 | 将 `max_results` 设为所需篇数。单次检索超限时只保存部分结果，同步超限时会停止且不入库。 |
| 调整保存位置 | 在 `env` 里修改 `PUBMEARCH_RESULTS_DIR`。设置后，数据库默认存放在该目录，可用 `PUBMEARCH_DB_PATH` 单独指定数据库文件。 |
| 客户端连不上 | 检查 `command` 指向的文件是否存在。重启客户端后，让助手调用 `list_result_files`。返回空列表也表示连接成功。 |
| 能连接但检索失败 | 检查 `NCBI_USER_EMAIL` 和 MCP 进程的联网权限。若返回 `network_disabled`，可[离线导入 PubMed 的 .nbib 文件](docs/reference.md#offline)。正常的零命中不会生成文件。 |
| 月度篇数少于年度篇数 | 缺少月份的论文仍可计入年度统计。`excluded_date_count` 会报告本次排除的篇数。 |
