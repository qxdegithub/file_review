# Docker 部署与全量测试报告

- 报告日期：2026-12-24
- 项目目录：`/Users/qinxin/Documents/ChatGPT/all_file_review`
- Docker Client / Server：29.8.2
- Docker Compose：v5.6.0
- 部署状态：**通过，服务保持运行**

## 1. 结论

项目已在 Docker 中完成镜像构建、独立测试容器执行和完整 Compose 栈部署。最终结果：

| 项目 | 结果 |
| --- | --- |
| API 运行镜像 `all_file_review-api` | 构建成功 |
| React/Nginx 镜像 `all_file_review-web` | 构建成功 |
| 独立测试镜像 `all_file_review-test` | 构建成功 |
| Compose 端到端测试镜像 `all_file_review-smoke` | 构建成功 |
| PostgreSQL 16、API、Web 健康状态 | 全部 healthy |
| Ruff | 通过 |
| pytest | 62 passed，0 failed，0 skipped |
| 真实图片 OCR | 通过，识别 `INVOICE 12345` |
| 真实扫描 PDF OCR | 通过，输出第 1 页 OCR 警告 |
| 跨容器 E2E | 通过 |
| PostgreSQL 重启后业务恢复 | 通过 |
| API 重启后历史数据持久性 | 通过 |

## 2. 运行环境

`docker compose ps` 确认以下三个常驻服务正在运行并通过健康检查：

| 服务 | 镜像 | 端口 | 状态 |
| --- | --- | --- | --- |
| db | `postgres:16-alpine` | 内部 5432 | healthy |
| api | `all_file_review-api` | `8000:8000` | healthy |
| web | `all_file_review-web` | `5173:80` | healthy |

运行入口：

- Console：<http://localhost:5173>
- API 文档：<http://localhost:8000/docs>
- 容器内健康检查会真实执行 `SELECT 1`，数据库不可用时返回 `503`。

API 镜像包含 Python 3.12、Tesseract 5.5.0、英文 OCR、简体中文 OCR、DejaVu 字体及全部锁定运行依赖。Web 镜像由 Node 22 阶段构建，最终由 Nginx 1.27 提供静态文件和 `/api` 反向代理。

## 3. 容器内自动化测试

执行命令：

```bash
docker compose --profile test run --rm test
```

实际结果：

```text
tesseract 5.5.0
All checks passed!
.............................................................. [100%]
real OCR smoke passed: {
  'image_text': 'INVOICE 12345',
  'pdf_pages': 1,
  'pdf_warnings': ['第 1 页使用 OCR'],
  'tesseract_font': True
}
```

验证内容：

1. Ruff 检查全部后端源码、测试和脚本。
2. pytest 执行 62 个用例，包括用户隔离、文件解析转换矩阵、规则、风险、人工复核、审批和 Trace。
3. 测试阶段真实调用 Tesseract，而非模拟 OCR 适配器。
4. PNG 图片实际生成、OCR 识别并检查文字、宽高和 `ocr=true`。
5. 图片转换为真实 PDF 后通过扫描 PDF 分支 OCR，检查页数及 OCR 警告。

## 4. 跨容器端到端测试

执行命令：

```bash
docker compose up -d --build --wait
docker compose --profile test run --rm smoke
```

测试请求从 `smoke` 容器进入 `web` 的 Nginx，经 `/api` 代理到 `api`，数据写入 `db` 的 PostgreSQL，文件写入 API 的独立 artifact volume。

最终运行结果摘要：

```json
{
  "status": "passed",
  "review_id": "057bbd26-e10b-4173-84f2-ab518a868ee6",
  "trace_id": "10fe40e3f248474faaa4b0e7a75cd5b9",
  "score": 100,
  "risk_level": "critical",
  "final_status": "approved",
  "trace_spans": 11,
  "persistence_checked_review_id": "9db7351d-f1e5-4c4f-8243-67e207fcf326",
  "checks": [
    "nginx frontend",
    "nginx api proxy",
    "postgres persistence",
    "document upload and markdown",
    "parallel retrieval and trace",
    "user isolation",
    "legal review handoff",
    "approval handoff",
    "assignment revocation",
    "restart persistence"
  ]
}
```

端到端验证包括：

- Nginx 提供 React Console，且 `/health` 经代理检查数据库。
- 上传含“保证收益、无限责任、电子邮箱”的高风险合同并生成带定位锚点的 Markdown。
- 模板与规范检索、Diff、规则、风险计分和 Trace 持久化。
- Bob 无法读取 Alice 的审查和 Trace。
- Rita 收到法务任务并批准转审批。
- Dana 收到审批任务并最终批准。
- 法务和审批完成后，两人的任务访问授权均失效。
- 原始文件字节、Markdown、审查状态和人工决定可从 PostgreSQL 与 artifact volume 读取。

## 5. 重启恢复测试

### PostgreSQL 重启

首次测试中，重启数据库后的第一个业务请求返回 `500`。日志确认旧连接触发：

```text
psycopg.errors.AdminShutdown: terminating connection due to administrator command
```

修正：

- SQLAlchemy 连接池启用 `pool_pre_ping=True`，非 SQLite 连接每 1800 秒回收。
- `/health` 从进程存活检查升级为真实 `SELECT 1` 数据库就绪检查。

重新构建后再次执行：

```bash
docker compose restart db
docker compose up -d --wait db api web
docker compose --profile test run --rm smoke
```

结果：数据库恢复后业务请求直接成功，无需重启 API，跨容器 E2E 通过。

### API 重启与历史数据

重新执行：

```bash
docker compose restart api
docker compose up -d --wait db api web
docker compose --profile test run --rm -e EXISTING_REVIEW_ID=9db7351d-f1e5-4c4f-8243-67e207fcf326 smoke
```

API 重启后，新审查流程成功，同时重启前的审查仍可由所有者读取，状态为 `approved`，审批决定仍为 `approved`。结果表明业务数据保存在 PostgreSQL 命名卷中，不依赖 API 进程内存。

## 6. 构建过程中发现并修正的问题

1. **Debian HTTP 源不稳定**：`deb.debian.org` 在 Docker 网络中对多个 arm64 包返回 500/EOF。改用 HTTPS、移除可选 `trixie-updates` 源，并在同一构建层对缺失包执行多轮 apt 下载重试。
2. **pip 宽版本回溯**：直接 `pip install .` 会尝试多个 LangGraph 版本并导致构建缓慢、结果不确定。新增由 `uv.lock` 导出的 `requirements.lock`，Docker 按精确版本安装。
3. **数据库重启旧连接**：引入连接预检和有效健康检查，修正后的重启回归通过。

## 7. 复现命令

```bash
# 构建所有测试和运行镜像
docker compose --profile test build

# 容器内全量测试、静态检查和真实 OCR
docker compose --profile test run --rm test

# 完整部署
docker compose up -d --build --wait

# 跨容器 E2E
docker compose --profile test run --rm smoke

# 查看部署状态
docker compose ps
```

当前 Compose 部署为单个模块化 API 服务，不是独立微服务群；本次报告验证的是当前仓库实现的 Docker 兼容性、运行正确性和重启持久性，不等同于生产级高可用、行级数据库隔离或灾难恢复认证。
