# 人工维护与功能扩展指南

本文面向后续接手开发、审查和测试的人员。目标不是解释每一行代码，而是回答三个问题：

1. 一个需求应该改哪些文件？
2. 哪些契约和权限边界不能破坏？
3. 改完后最低需要补哪些测试和文档？

需要看正反代码示例和大白话解释时，请先阅读 [大白话代码规范](CODE_STYLE.md)。

## 1. 维护原则

- **先领域、后模型。** 能从结构化事实确定判断的内容放入 `clauses.py` 和确定性规则；模型只处理需要语义表达的部分。
- **原始结果不可覆盖。** 自动审查保留在 `Review.original_result`，人工确认、误报和决定只更新当前结果并记录审计。
- **用户隔离由服务端执行。** 任何列表、详情、下载、Trace、Bad Case 都必须按 `tenant_id` 和所有权/任务授权过滤，不能依赖前端隐藏。
- **新增表可自动创建，修改旧表必须有迁移方案。** 当前启动时调用 SQLAlchemy `create_all` 可以创建新表，但不会给已有表自动加列。
- **确定性结果必须可解释。** 规则要有稳定编号、严重程度、证据定位、说明、建议和回归用例。
- **Trace 和审计不是同一个东西。** Trace 用于解释执行过程；审计记录正式操作。重要决定不能只依赖可清理的运行 Span。
- **业务逻辑不下沉到 React。** 前端负责编辑、展示和调用 API，不计算正式风险等级、权限或人工分流。

## 2. 代码地图

| 位置 | 责任 | 常见修改场景 |
| --- | --- | --- |
| `backend/src/file_review/api.py` | FastAPI 路由、请求模型、响应聚合、生命周期种子 | 新 API、页面所需查询、上传参数 |
| `backend/src/file_review/access.py` | 租户、所有者、显式任务授权 | 新资源共享方式、权限判断 |
| `backend/src/file_review/security.py` | JWT、密码、Principal、角色 | 登录认证、角色策略 |
| `backend/src/file_review/models.py` | SQLAlchemy 表与持久化字段 | 新业务对象、索引、关联 |
| `backend/src/file_review/parsing.py` | 文件识别、格式适配器、Markdown 和定位 | 新格式、解析修复、安全限制 |
| `backend/src/file_review/storage.py` | 租户前缀对象存储 | 原件、Markdown、派生文件存取 |
| `backend/src/file_review/extraction.py` | 字段模式、提示词、模型/启发式抽取 | 新字段类型、抽取逻辑、模型网关 |
| `backend/src/file_review/knowledge.py` | 知识草稿、不可变版本、发布 | 新知识类型、发布规则 |
| `backend/src/file_review/retrieval.py` | 可见范围、向量/关键词混合检索 | 检索策略、索引、重排 |
| `backend/src/file_review/clauses.py` | 合同条款识别、领域字段归一化、版本比较 | 新条款类型、结构化字段、增量比较 |
| `backend/src/file_review/analysis.py` | 模板对齐、Diff、推荐措辞 | 对齐算法、建议模板 |
| `backend/src/file_review/rules.py` | 规则编译、规则执行、风险计分 | 新规则操作符、评分政策 |
| `backend/src/file_review/workflow.py` | LangGraph 节点、并行分支、Trace、结果快照 | 新处理阶段、流程顺序 |
| `backend/src/file_review/human.py` | 法务确认/误报、人工决定、审批 | 人工状态机、重算和授权撤销 |
| `backend/src/file_review/evaluation.py` | Golden 输入、预期值、实际结果 | 新回归样例、质量门禁 |
| `backend/src/file_review/seed.py` | 演示账号、模板、知识、内置规则目录 | 新内置规则、演示资料 |
| `backend/src/file_review/observability.py` | Span、耗时、审计写入 | Trace 属性、审计动作 |
| `frontend/src/api.ts` | Bearer Token 和统一请求/错误处理 | 新请求方式、认证头 |
| `frontend/src/types.ts` | 前端 API 契约类型 | 后端结果字段变化 |
| `frontend/src/App.tsx` | 登录壳、导航和页面选择 | 新页面入口 |
| `frontend/src/components/*` | 各业务页面 | 表单、结果展示、人工操作 |
| `frontend/src/styles.css` | 设计令牌和页面样式 | 新组件、响应式适配 |
| `backend/tests/*` | 单元、集成、安全和系统回归 | 所有功能改动必须同步 |
| `frontend/src/test/*` | React 交互和状态测试 | 页面可见行为变化 |
| `docker-compose.yml`、`backend/Dockerfile` | 运行拓扑和镜像 | 新依赖、服务、健康检查 |

## 3. 一次审查的实际数据流

```text
POST /api/reviews
  → ingest_document()
  → parse_document()
  → 原件 / Markdown / 定位单元落对象存储
  → run_review()
  → LangGraph:
      route
       ├─ retrieve_templates
       └─ retrieve_policies
      → extract_and_diff
         ├─ 字段抽取
         ├─ 合同条款识别与归一化
         ├─ 与父版本比较（可选）
         └─ 模板逐条 Diff
      → evaluate_rules
      → calculate_risk
      → recommend
      → finalize
  → Review.result + findings + Trace + 任务分配
```

关键数据约定：

- `Document.canonical.units`：所有下游定位的基准，不得随意改变定位字段语义。
- `Review.manifest`：本次审查固定的输入版本，包括字段、父版本、模板和规则版本。
- `Review.original_result`：自动审查的不可变快照。
- `Review.result`：当前有效结果，可包含人工误报状态，但原始分数仍保留。
- `Review.result.clauses`：结构化条款、归一化字段、文字指纹和定位。
- `Review.result.incremental`：父亲审查、变化/未变化条款及事实字段前后值。
- `Finding.rule_code`：内置稳定编号，如 `LEGAL-LIAB-001`；用户规则没有编号时为空。

## 4. 常见修改配方

### 4.1 新增一种文件格式

1. 在 `parsing.py` 的 `detect_format()` 增加基于文件内容的识别，不只看扩展名。
2. 实现 `_parse_<format>()`，只返回 `ParsedDocument`：`format`、`mime_type`、`markdown`、`units`、`metadata` 和 `warnings`。
3. 每个内容块必须提供稳定 `locator`，例如页码、段落、单元格或字符范围。
4. 加密、宏、超限、路径穿越、损坏或不支持的编码必须抛出 `ParseError`。
5. 在 `frontend/src/components/ReviewsPage.tsx` 的文件选择提示中更新说明。
6. 在 `backend/tests/test_markdown_conversion_matrix.py` 添加成功、边界和失败用例，并更新 `docs/MARKDOWN_CONVERSION_TEST_REPORT.md`。

通常不需要修改工作流：解析器输出统一 `units` 后，字段抽取、条款识别、Diff 和 Trace 会自动复用。

### 4.2 新增提取字段类型或字段行为

- 字段模式规范化：`extraction.py` 的 `normalize_field()`。
- 提示词：`extraction_template()` 和 `build_extraction_prompt()`。
- 无模型降级：`heuristic_extract()`；找不到必须保持 `missing/ambiguous`，不得猜测。
- 结果 Markdown：`render_extracted_markdown()`。
- 前端编辑和展示：`ReviewsPage.tsx`、`ReviewDetail.tsx`、`types.ts`。
- 测试：覆盖有证据、无证据、冲突、错误模型 JSON 和模型不可用降级。

模型输出进入正式风险前必须经证据校验；不要让模型直接决定路径、权限或正式分数。

### 4.3 新增合同条款类型或归一化字段

1. 在 `clauses.py` 的 `CLAUSE_TYPES` 添加类型和关键词。
2. 在 `normalize_clause()` 添加结构化字段；未知值使用 `unknown` 或 `None`，不要伪造默认事实。
3. 若字段影响版本增量，确认 `text_hash` 和 `normalized` 能被 `compare_contract_versions()` 稳定比较。
4. 在 `frontend/src/components/ReviewDetail.tsx` 的 `clauseTypeLabels` 添加中文名称。
5. 在 `seed.py` 的重用规则中使用新字段，并保持稳定 `code`。
6. 在 `evaluation.py` 增加正例和反例，至少覆盖无数字、边界值、已出现/缺失、中文数字。

例如新增“审计权”时，应返回类似：

```json
{
  "clause_type": "audit",
  "normalized": {
    "audit_right": true,
    "notice_days": 3
  }
}
```

### 4.4 新增规则

先判断规则属于哪一类：

| 类型 | 适用条件 | 实现 |
| --- | --- | --- |
| 确定性规则 | 可从文本、字段、条款事实稳定计算 | `rules.py` 操作符 + `RuleDefinition` |
| 模型辅助标准 | 需要语义判断且必须引用证据 | `kind=criterion` + 模型输出校验 |
| 模板偏差 | 与标准模板条款逐条比较 | `diff_documents()` |

普通用户规则通过 `/api/rules/draft` 创建草稿，管理员发布。内置合同规则放在 `seed.py` 的 `BUILTIN_CONTRACT_RULES`，必须：

- 使用稳定编号，如 `LEGAL-PAY-001`，编号发布后不复用、不改语义。
- 写明 `clause_type`、`field`、阈值、严重程度、是否强制人工。
- 提供 `recommendation` 推荐措辞。
- 添加 Golden Eval 用例。
- 如果新增操作符，同时扩展 `evaluate_rule()` 和 `test_retrieval_analysis_rules.py`。

规则库已有数据时，`seed_builtin_rule_catalog()` 会按名称补齐缺失的内置规则；修改既有规则语义应发布新版本，不要直接覆盖历史结果。

### 4.5 新增或调整风险评分

- 分值和阈值入口：`rules.py` 的 `SEVERITY_POINTS`、`score_findings()`。
- 强制人工条件：`workflow.py` 的 `calculate_risk()` 和各规则的 `gate_required`。
- 人工重算：`human.py` 的 `resolve_finding()`，必须继续复用同一计分函数。
- 输出字段：`Review.score`、`risk_level`、`requires_legal_review` 和 `result.risk`。

任何评分调整都要验证：

- 相同输入、规则版本和策略产生相同分数。
- 误报排除后只重算有效发现。
- 原始结果不可被覆盖。
- 高风险/严重风险、强制人工规则和阻断性未知项仍进入 Legal Review。

### 4.6 新增知识类型

1. 在 `knowledge.py` 的 `ALLOWED_KINDS` 添加类型。
2. 在 `retrieval.py` 调用处决定哪些工作流分支能检索它。
3. 在 `frontend/src/types.ts`、`KnowledgePage.tsx` 和 `ui.tsx` 添加展示标签。
4. 检查租户、团队、个人范围和草稿状态过滤。
5. 测试草稿不可检索、同租户他人私有不可检索、发布后可见范围正确、跨租户不可见。

### 4.7 新增 LangGraph 节点

1. 在 `workflow.py` 的 `ReviewState` 声明节点读取和写入的键。
2. 在 `_build_graph()` 内实现纯业务节点，通过 `timed_span()` 写入 Trace。
3. 明确加边：串行、并行 fan-out，或 `add_edge([...], join)` 汇聚。
4. 把稳定业务结果放入 `finalize()` 的 `result`，不要保存 ORM 对象到 Graph State。
5. 并行分支不要写同一个 SQLAlchemy Session；检索分支使用独立只读会话，由汇聚节点统一写 Span。
6. 测试正常路径、分支缺失、异常 Trace 和相同输入可重复。

### 4.8 新增 API

FastAPI 路由集中在 `api.py`，每类接口都必须有：

1. Pydantic 请求模型和输入长度/枚举校验。
2. `principal: Principal = Depends(_principal)` 认证。
3. `session: Session = Depends(_db)` 数据库会话。
4. 所有权/授权判断；不能只按客户端传入的 ID 读取。
5. 写入操作调用 `audit()`，长流程写入 Span。
6. 无权资源返回 404，不确认资源存在。
7. API 集成测试覆盖成功、未认证、跨用户、跨租户和非法输入。

新增查询还要更新 `frontend/src/types.ts` 和调用页面；不要在前端手写与后端不一致的重复 DTO。

### 4.9 新增 React 页面

1. 在 `frontend/src/components/` 创建页面组件。
2. 在 `types.ts` 声明接口响应类型。
3. 在 `App.tsx` 的 `Page`、`navItems` 和内容分支注册。
4. 状态至少包含加载、空数据、错误、成功通知和权限不足。
5. 页面不得自行把证据不可用的内容显示为“已确认”。
6. 在 `frontend/src/styles.css` 使用现有设计变量和响应式规则。
7. 在 `frontend/src/test/` 用 Testing Library 测用户可见行为，不只测内部 state。

### 4.10 新增数据库对象

- 新表：在 `models.py` 增加模型，`db.create_all()` 会在启动时创建。
- 新索引：在 `mapped_column(..., index=True)` 声明，并评估 PostgreSQL 查询。
- 新关系：显式包含 `tenant_id`、`owner_id`，需要协作时再使用任务授权表。
- 修改已有表：`create_all` 不会加列。生产演进必须引入 Alembic migration，先备份、再迁移、最后升级应用；当前演示环境不要直接删除持久卷。

### 4.11 新增 Golden Eval 或 Bad Case 能力

- 固定输入与预期：`evaluation.py` 的 `EVALUATION_CASES`。
- 运行与结果：`run_rule_evaluation()`，结果必须同时返回输入、预期、实际和通过状态。
- 页面：`QualityPage.tsx`，位于侧栏“质量评估”。
- Bad Case 持久化：`BadCase` 模型和 `/api/bad-cases`。
- Bad Case 默认个人私有，关联审查要有访问权限，解决时必须填写治理方案并写审计。

## 5. 前端与后端契约变更

当 `Review.result` 增加稳定字段时，按顺序修改：

1. `workflow.py::finalize()` 写入结果。
2. `api.py::_review_summary()` 仅在列表确实需要时增加摘要字段；完整内容留在详情。
3. `frontend/src/types.ts`。
4. 详情/列表组件。
5. 后端 API 测试和前端组件测试。

删除或改名已有字段前先搜索：

```bash
rg "字段名" backend frontend docs
```

已经持久化的 `Review.result` 不能假定都有新字段。前端必须把新增字段视为可选并提供空态；后端读取旧版本时也要提供默认值。

## 6. 权限修改检查表

任何涉及读取或共享的新功能都要回答：

- 数据属于哪个 `tenant_id`？
- 默认是否仅 `owner_id` 可见？
- 法务或审批人是否只有任务分配期间的最小访问权？
- 列表、详情、搜索、下载、Trace、导出是否使用同一授权规则？
- 管理员是否意外获得了私有内容访问？
- 任务完成后授权是否撤销？
- 删除/解决操作是否记录 actor、时间和理由？

禁止重新引入客户端可伪造的 `x-user-id`、`x-role` Header 作为认证依据。

## 7. 可追溯性检查表

新流程步骤至少记录：

- 稳定的 `kind`，例如 `document.clauses`。
- 人类可读 `name`。
- `trace_id`、`parent_span_id`、`review_id`。
- 耗时、状态和错误。
- 结构化输入版本/数量，不把无关正文或密钥塞进普通 Span。
- 影响正式决定的审计动作。

Trace 查询必须继承资源访问权限。

## 8. 人工维护的最低验证

按改动风险选择，但提交前至少执行：

```bash
# 后端静态检查
.venv/bin/ruff check backend/src backend/tests

# 全量后端回归
.venv/bin/python -m pytest backend/tests -q

# 前端类型、打包和交互测试
cd frontend
npm run build
npm test
```

对应专项：

- 解析：`pytest backend/tests/test_markdown_conversion_matrix.py`
- 合同条款/增量/评估/Bad Case：`pytest backend/tests/test_contract_intelligence.py`
- 规则：`pytest backend/tests/test_retrieval_analysis_rules.py test_rules_and_parsing.py`
- 权限：`pytest backend/tests/test_security_api.py test_isolation_and_knowledge.py`
- 人工流程：`pytest backend/tests/test_human_outcomes.py test_review_flow.py`
- Trace：`pytest backend/tests/test_trace_workflow_contracts.py`
- Docker 与真实 OCR：`docker compose --profile test run --rm test`
- Compose 端到端：`docker compose up -d --build --wait && docker compose --profile test run --rm smoke`

## 9. 完成定义

一个功能只有同时满足以下条件才算完成：

- 领域规则、权限和失败路径有明确实现，不靠页面约定。
- API、持久化结果和前端类型一致，旧数据可安全读取。
- 新行为有自动测试，修复缺陷时先写能复现的回归用例。
- Trace、审计和人工流程不会因新分支绕过。
- Docker/依赖/配置变化已更新 Compose 和文档。
- README、本指南或专项报告已更新，后来者能找到入口。

