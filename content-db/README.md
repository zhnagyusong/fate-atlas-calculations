# Fate Atlas 公共内容数据库 / Public content catalog

独立的 SQLite 资料目录，供编辑、SEO 检查和公开资料复用。根目录的计算模块仍可独立使用。本目录与观星集线上账号、支付、报告及使用额度数据库无连接。

The committed seed contains only first-party public catalog fields: method descriptions, guide URLs and dates, and bilingual tool Q&A. It excludes customer records, Search Console data, logs, credentials, payment settings, legal notices and raw API payloads. The seed was imported from the public site-info and sitemap renderers on the deployed v92 source (2026-11-29). Presence in the catalog or sitemap does **not** mean a page was indexed or cited.

## 本地重建和查询

Python 3.10+ and SQLite 3.37+ (standard library only). From the repository root:

```sh
python3 -m unittest discover -s content-db
python3 content-db/catalog.py build --db build/fateatlas-content.sqlite
sqlite3 build/fateatlas-content.sqlite "SELECT title, url FROM sources ORDER BY modified DESC, title LIMIT 10;"
```

| 表 | 内容 |
|---|---|
| methods | 方法、区域、正式入口和英文入口 |
| sources | 导读标题、简介、正式 URL 和站点声明的内容日期 |
| method_sources | 方法和导读的多对多关联 |
| answers | 方法问答，简中和英文分开 |
| metadata | 数据源网址、版本和数据摘要 |

## 数据更新 / Update process

改动先在网站发布。更改目录代码、JSON 或工作流的提交合入主分支后，会自动对比正式站。也可在 Actions → **Public content catalog** → **Run workflow** 手动对比。打开该次运行的 **fateatlas-public-content-candidate**，其中有候选 JSON、SQLite 和差异报告。外部 fork 的 PR 仅执行离线重建。也可从本地运行：

```sh
python3 content-db/catalog.py refresh --output build/catalog-candidate.json
git diff --no-index content-db/catalog.json build/catalog-candidate.json
python3 content-db/catalog.py build --input build/catalog-candidate.json --db build/fateatlas-content-candidate.sqlite
```

刷新只访问 fateatlas.net 的两个固定公开地址，拒绝重定向，并核对规范 URL、关联和 sitemap 日期。审查差异后，将候选 JSON 替换为新的 `content-db/catalog.json`，通过 PR 更新快照。Actions 只读仓库并生成制品，不自动写主分支或修改线上站点；不要提交 SQLite、构建结果或原始响应。收录、曝光及引用数据仍在各自后台或私有文件中管理。

The database can be rebuilt from the reviewed JSON and schema. The SHA-256 in SQLite fingerprints the catalog payload, not the website version or indexing state.
