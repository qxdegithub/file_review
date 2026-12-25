# File Review · 可追溯文件审查台

一个可本地运行的完整 Web 首版：上传文件后生成带原文定位的 Markdown，按用户字段抽取证据，并行检索模板与规范，执行逐条 Diff、确定性规则、风险计分与人工分流，并用同一 Trace 串联全过程。

前端为 React + TypeScript，后端为 Python/FastAPI，工作流使用 LangGraph，模型与提示词接入使用 LangChain，开发数据默认保存在 SQLite，可通过 Docker Compose 切换到 PostgreSQL。

## 已实现

- **文件接入与解析**：按文件内容识别 PDF、DOCX、XLSX、PPTX、CSV/TSV、TXT、Markdown、HTML、JSON、EML、图片 OCR 与一层安全 ZIP；保留页、段落、工作表/单元格、幻灯片或字符定位；输出带 `loc:...` 锚点的 Markdown。
- **用户字段与提示词**：页面可新增字段名称、标识、类型、说明及必填性。系统把字段模式转换为结构化抽取提示词；未配置模型时使用本地可解释抽取，无证据的字段保持未知。
- **知识库**：可上传文件或在线编写要求，统一保存为草稿与不可变版本；支持模板、规范/政策、审核手册与规则来源，具有分类、标签、范围和发布状态。
- **检索与 Diff**：LangGraph 从路由节点并行执行模板检索和规范检索，使用可重复的本地哈希向量与关键词混合评分；在汇聚节点逐条对齐条款，标记一致、修改、缺失和新增。
- **规则与风险**：自然语言要求先编译成草稿。可计算要求成为受限声明式确定性规则，语义要求成为带证据约束的模型辅助标准。风险项目去重计分，默认分数上限 100，规则可要求强制人工。
- **合同条款智能化**：将付款、责任限制、知识产权、续约、终止和争议解决等条款归一化为结构化字段；内置 `LEGAL-PAY-*`、`LEGAL-LIAB-*`、`LEGAL-IP-*` 等稳定规则编号，并输出证据定位和推荐措辞。
- **版本增量复审**：新文件可关联自己的上一版审查，系统比较归一化事实与条款文字，只对发生变化的条款重新执行规则，并保留增量差异和 Trace。
- **质量评估闭环**：内置五个合同 Golden Eval，页面同时展示输入、预期和实际结果；用户可记录个人私有 Bad Case、关联审查并填写治理方案后关闭。
- **人工流程**：高风险/严重风险、强制人工规则及阻断性未知项进入 Legal Review；审核员可确认或标记误报并重新计分，可附理由批准、退回或拒绝。批准后或自动放行后进入审批队列。
- **Trace**：记录文件检查、解析、路由、并行检索、抽取、Diff、规则、风险、分流和人工决定。Trace Explorer 可按 Trace ID、审查编号、阶段、文件哈希或知识条目查询。
- **React Console**：包含登录、审查列表与字段构建器、Markdown、字段证据、双栏 Diff、风险及建议、知识和规则工作台、法务/审批队列、Trace 瀑布与 Span 检查器。
- **演示数据**：首次启动自动创建合同模板、审核规范、复核手册和五条规则；种子数据只存在 `demo` 租户。

## 快速启动

### Docker Compose

```bash
docker compose up --build
```

打开 <http://localhost:5173>。API 文档位于 <http://localhost:8000/docs>。

Compose 启动：

- PostgreSQL 16，保存业务、规则、审批和 Trace 数据。
- FastAPI API，保存原件、Markdown 和受控产物到独立 Docker 卷。
- React 静态站点，由 Nginx 提供并把 `/api` 代理到后端。

生产部署前必须通过 `FILE_REVIEW_JWT_SECRET` 替换演示密钥，并更新数据库密码。

服务器部署可通过 `.env` 的 `WEB_PORT`、`WEB_BIND_ADDRESS`、`API_PORT`、`API_BIND_ADDRESS` 调整宿主机端口和监听地址。`/docs`、`/redoc`、`/openapi.json` 可由 Web 容器统一代理，因此外部通常只需开放 Web 端口。

已有基础镜像也可通过 `POSTGRES_IMAGE`、`NODE_IMAGE`、`NGINX_IMAGE` 复用，避免重复下载；默认值保持本地开发使用的版本。

网络较慢的服务器可用 `PIP_INDEX_URL` 指定可访问的 Python 包镜像；默认使用官方源。

容器化回归和真实 OCR 测试：

```bash
# 镜像内执行 Ruff、62 个 pytest 用例、真实图片和扫描 PDF OCR
docker compose --profile test run --rm test

# 启动完整栈并通过 Nginx 代理执行跨容器 E2E
docker compose up -d --build --wait
docker compose --profile test run --rm smoke
```

Docker 构建使用 `requirements.lock` 固定运行依赖。测试镜像内置 Tesseract 5、`chi_sim` 中文语言包和 DejaVu 字体。完整部署结果见 [docs/DOCKER_TEST_REPORT.md](docs/DOCKER_TEST_REPORT.md)。

### 本地开发

需要 Python 3.12、uv、Node.js 22 和 npm。

```bash
uv sync --python 3.12
cd frontend && npm install && cd ..
```

终端一：

```bash
UV_CACHE_DIR=/tmp/file-review-uv-cache uv run uvicorn file_review.api:app \
  --app-dir backend/src --reload --port 8000
```

终端二：

```bash
cd frontend
npm run dev
```

不配置 `MODEL_BASE_URL` 即可完整运行。要使用 OpenAI 兼容模型，可在 `.env` 或进程环境中设置 `MODEL_BASE_URL`、`MODEL_API_KEY` 和 `MODEL_NAME`。模型请求只从后端发出，失败时回退到本地抽取并在结果中标注 `heuristic_fallback`。

## 人工维护与扩展

后续维护请先阅读 [开发与扩展指南](docs/DEVELOPMENT_GUIDE.md)。其中给出了模块责任、完整数据流、权限与 Trace 检查表，以及新增文件格式、字段类型、合同条款、规则、知识类型、工作流节点、API、React 页面和数据库对象时的逐步修改位置及最低测试要求。

代码写法和正反示例见 [大白话代码规范](docs/CODE_STYLE.md)：强调小函数、清晰类型、数据驱动规则、薄路由、可拆分页面和按行为测试。

## 演示身份

所有演示账号密码均为 `demo-password`。

| 账号 | 租户 | 角色 | 用途 |
| --- | --- | --- | --- |
| `alice@demo.local` | demo | user | 上传文件、私有知识草稿 |
| `bob@demo.local` | demo | user | 验证同租户其他用户无法看到 Alice 的默认私有资源 |
| `reviewer@demo.local` | demo | legal_reviewer | 查看分配到自己的法务任务并作决定 |
| `dana@demo.local` | demo | approver | 处理自动放行或法务批准后的审批任务 |
| `admin@demo.local` | demo | admin | 发布组织级知识与规则 |
| `mallory@other.local` | other | user | 验证跨租户隔离 |

建议用 Alice 上传一份含“保证收益”“无限责任”、缺少“违约责任”和“争议解决”的合同，然后切换 Rita 完成法务复核、Dana 完成审批。Alice 页面会保留原始结果及两层人工决定。

## 用户隔离

当前首版在应用服务层落实以下边界，并已有自动化测试：

- 文档、审查、草稿、提取方案、审批任务和 Trace 均记录 `tenant_id` 与 `owner_id`。
- 审查列表只返回本人创建、有效法务分配或待本人审批的任务。
- 对无权资源的详情、原件、Markdown 和 Trace 返回 `404`，不确认资源是否存在。
- 法务任务完成或审批完成后，相应授权立即失效；上传人不能审核自己的文件。
- 私有知识草稿无论是否发布都只对所有者可见；团队共享要求相同团队；组织级知识需管理员发布。
- 管理员默认只拥有治理能力，不能读取其他用户的私有文件。
- 原件与派生 Markdown 的存储路径均包含租户前缀；没有凭据无法直接读取本地卷。
- 检索先枚举当前用户可见的已发布知识，再计算和排序分数，不使用“先检索再过滤”的实现。
- Trace 写入检索查询的哈希和长度，不把文件正文写入普通 Span 属性；模型提示词模式保存在受控审查结果中。

## 主要接口

| 范围 | 接口 |
| --- | --- |
| 身份 | `POST /api/auth/login`、`GET /api/auth/me` |
| 字段方案 | `GET/POST /api/extraction-profiles` |
| 审查 | `POST/GET /api/reviews`、`GET /api/reviews/{id}` |
| 产物 | `GET /api/reviews/{id}/markdown`、`GET /api/reviews/{id}/original` |
| 法务 | `GET /api/legal/tasks`、`POST /api/reviews/{id}/legal-decision` |
| 发现处理 | `POST /api/reviews/{id}/findings/{finding_id}/resolution` |
| 审批 | `GET /api/approvals`、`POST /api/approvals/{id}/decision` |
| 知识 | `GET/POST /api/knowledge`、`POST /api/knowledge/{id}/publish` |
| 规则 | `GET /api/rules`、`POST /api/rules/draft`、`POST /api/rules/{id}/publish` |
| 质量评估 | `GET /api/evals/cases`、`POST /api/evals/run` |
| Bad Case | `GET/POST /api/bad-cases`、`PATCH /api/bad-cases/{id}` |
| Trace | `GET /api/traces`、`GET /api/traces/{trace_id}` |

OpenAPI 交互文档由 FastAPI 自动生成。错误响应使用 HTTP 状态码：`401` 未认证、`403` 已认证但不能执行操作、`404` 无权访问或不存在、`422` 输入/解析/业务状态错误。

## 风险计算

默认分值为低 10、中 25、高 50、严重 75，按风险类别去重后求和，总分上限 100。默认等级：

| 等级 | 分数 |
| --- | --- |
| 低 | 0–24 |
| 中 | 25–49 |
| 高 | 50–74 |
| 严重 | 75–100 |

高风险、严重风险、命中 `gate_required` 的规则以及无法判断的阻断性规则都会进入 Legal Review。人工把发现标记为误报后从有效项目排除并重新计算；原始结果保留在审查的不可变 `original_result` 中。

修改建议由发现类型、模板标准条款和规则说明生成，页面允许复制。系统不会自动改写原始文件。

## 验证

```bash
UV_CACHE_DIR=/tmp/file-review-uv-cache uv run ruff check backend/src backend/tests
UV_CACHE_DIR=/tmp/file-review-uv-cache uv run pytest backend/tests -q
cd frontend && npm run build
```

后端测试覆盖：

- 高风险合同进入法务、审核员批准、审批人批准完整链路。
- 低/中风险标准合同自动进入审批。
- 同租户其他用户、跨租户用户无法读取详情、原件、Markdown 或 Trace。
- 法务和审批完成后任务授权失效。
- 上传者不能自审，高风险批准必须填写理由。
- 误报后重新计分且原始结果不被覆盖。
- 私有草稿、私有发布、团队发布与组织级规则的可见性。
- DOCX/XLSX/PPTX 解析与定位、安全 ZIP、Diff、规则编译和确定性评分。
- 容器镜像构建、真实 OCR、PostgreSQL 运行、Nginx API 代理、容器重启重连及历史数据持久性。

测试体系入口：

- [TEST_STRATEGY.md](docs/TEST_STRATEGY.md)：单元、集成、系统、UAT、白/灰/黑盒、功能专项、性能、非功能、自动化及发布准出。
- [TEST_DESIGN.md](docs/TEST_DESIGN.md)：按 15 个业务/技术模块设计的用例矩阵与自动化状态。
- [UAT_PLAN.md](docs/UAT_PLAN.md)：Alpha 内部验收、Beta 外部试用、角色场景与签字标准。
- [MARKDOWN_CONVERSION_TEST_REPORT.md](docs/MARKDOWN_CONVERSION_TEST_REPORT.md)：文件转换矩阵及实际结果。

当前后端收集 88 个用例（默认执行 87 个，真实服务黑盒系统测试 1 个按环境启用），React Console 有 10 个自动组件交互用例。后端分支覆盖率基线为 88%，CI 最低门槛为 70%；前端语句覆盖率基线为 62.69%，分支覆盖率基线为 51.05%。

## 目录

```text
backend/
  src/file_review/
    api.py            FastAPI 路由、登录与响应聚合
    access.py         租户/所有者/任务授权判断
    parsing.py        文件格式适配器
    storage.py        租户前缀对象存储
    extraction.py     字段提示词与抽取
    retrieval.py      混合检索
    analysis.py       逐条对齐与修改建议
    clauses.py        合同条款识别、领域字段归一化和版本比较
    evaluation.py      固定规则目录 Golden Evaluation
    rules.py          编译器、确定性规则和风险引擎
    workflow.py       LangGraph 工作流与 Trace
    human.py          法务复核、计分重算与审批
  tests/              端到端与单元测试
frontend/src/         React Console
docker-compose.yml    本地部署
```

## 首版边界

这是可运行、可测试的纵向首版。以下生产化能力尚未实现，不能把它直接当作受监管环境的生产系统：

- 当前部署是一个模块化 API 进程，代码按 Review、Document、Knowledge、Workflow、Analysis、Decision、Approval、Trace 和 Model Gateway 边界组织。Docker Compose 尚未把这些模块拆成独立进程，也没有 RabbitMQ 事务 outbox 或跨服务事件契约。
- 隔离由服务层授权和测试保证；PostgreSQL 行级安全、每租户数据库账号与独立加密密钥尚未接入。
- LangGraph 使用进程内检查点，恢复状态与结果保存在审查表；尚未接 PostgreSQL/Redis 持久检查点和独立 Worker。
- 审批 Webhook、向现有系统投递、死信重放与外部幂等回执尚未实现；当前使用内置审批队列。
- 增量审查已支持基于自己的父审查比较条款事实，但尚无完整“替换当前版本”、软删除及保留策略 API。
- 向量使用 256 维可重复哈希表示和 Python 余弦计算，适合演示与测试；大规模语料需替换为 pgvector 和嵌入模型。
- 模型质量评估、多模型重排、提示注入专项数据集、灾难恢复和容量压测仍需基于真实语料建设。

这些边界不影响本地体验当前纵向流程；它们也是后续从首版演进到参考微服务架构时明确的工程任务。
