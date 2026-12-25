# 测试策略与分类执行方案

## 1. 测试目标

测试体系围绕六个目标组织：

1. 保护用户和租户隔离，任何异常路径都不能扩大权限。
2. 保证“解析 → 字段 → 检索 → Diff → 规则 → 风险 → 人工”的结论可解释、可重复、可追溯。
3. 保证依赖异常、畸形输入和并发路径不会导致未受控 500、错误放行或数据覆盖。
4. 用最小快速用例保护函数逻辑，用接口集成用例保护模块协作，用真实部署用例保护上线流程。
5. 让性能、安全、兼容性、易用性和部署恢复都有明确验证方法和退出标准。
6. 把自动检查与必须由业务人员判断的 UAT 分开，避免“技术通过”被误认为“业务认可”。

## 2. 测试层次

| 层次 | 关注点 | 当前实现 | 运行方式 |
| --- | --- | --- | --- |
| 单元测试 | 函数、方法、内部逻辑、分支、边界 | 规则编译/执行、计分、Diff、向量、存储键、解析适配器、模型降级 | `pytest -m unit` |
| 集成测试 | 模块调用、数据库、对象存储、API 传参和状态一致 | TestClient 驱动的上传、检索、规则、Trace、法务和审批 | `pytest -m integration` |
| 系统测试 | 接近真实环境的整套服务，黑盒完整流程 | 环境变量启用的真实 HTTP 用例；Compose 健康与页面冒烟 | `SYSTEM_BASE_URL=... pytest -m system`；`make docker-smoke` |
| 验收测试 UAT | 业务方确认是否满足实际工作需求、能否上线 | Alpha 内部验收、Beta 外部试用清单 | [UAT_PLAN.md](UAT_PLAN.md) |

### 单元测试

- 纯函数优先，不依赖网络、生产数据库或真实时钟。
- 使用固定输入、临时目录、临时 SQLite 和可替换模型。
- 关键分支包含命中/未命中、存在/缺失、空值、最大值、重复项、非法格式。
- Python 运行 `pytest -m unit`；React 的格式化、状态和交互逻辑由 Vitest 执行。

### 集成测试

- 使用真实 FastAPI 路由、SQLAlchemy 临时数据库、本地对象存储和完整 LangGraph。
- 验证模块间实际传参：上传文件 ID、字段模式、知识版本、规则版本、风险结果、人工状态和 Trace。
- 验证状态改变后的再次访问：误报重算、任务完成、授权撤销、原始结果保留。
- 不 mock 核心数据库或授权判断，确保越权测试有真实意义。

### 系统测试

`backend/tests/test_system_live.py` 只依赖公开 HTTP 契约，不导入后端模块：

1. 调用健康检查。
2. 以 Alice 上传高风险合同。
3. 以 Bob 验证同租户不可见。
4. 以 Reviewer 查询任务、下载 Markdown 并批准。
5. 验证授权撤销和 Alice 看到的审批状态。
6. 查询完整 Trace。

运行方式：

```bash
SYSTEM_BASE_URL=http://127.0.0.1:8000 \
  UV_CACHE_DIR=/tmp/file-review-uv-cache \
  uv run --no-sync pytest backend/tests/test_system_live.py -q
```

系统测试会写入审查记录，只能指向一次性测试环境。Docker Compose 还提供独立 `smoke` 服务检查 API 健康、Web 静态页面和反向代理。

### 验收测试

UAT 不使用内部函数名或数据库字段，场景按业务角色、输入材料、工作步骤和可接受结果描述。Alpha 由产品、法务和开发共同验收，Beta 邀请真实外部用户用脱敏或合成数据试用。

## 3. 是否查看代码

| 分类 | 本项目的用例 | 约束 |
| --- | --- | --- |
| 白盒 | 单元测试、异常注入、分支覆盖 | 可依赖函数、内部状态和私有辅助函数 |
| 灰盒 | API 集成、React 组件测试 | 知道接口参数、状态码和组件结构，不绕过边界直接改数据库 |
| 黑盒 | 实时系统测试、Compose 冒烟、UAT | 只通过页面、HTTP 或外部接口操作和判断 |

白盒测试用于发现内部路径遗漏；接口和系统测试用于发现契约、权限和组合错误；UAT 只判断业务结果是否可接受。三类结果不能相互替代。

## 4. 功能与专项测试

| 类型 | 自动化/执行方式 | 主要用例 |
| --- | --- | --- |
| 功能测试 | Vitest、集成测试、手工 UAT | 登录、上传、字段构建、Markdown、Diff、建议、法务、审批、知识、规则 |
| 接口测试 | `pytest -m api` 与全套集成测试 | 请求参数、响应结构、401/403/404/422、权限和状态一致性 |
| 回归测试 | `pytest -m regression` | 解析、隔离、规则、计分、人工分支、Trace |
| 冒烟测试 | `pytest -m smoke`、实时系统测试、Compose smoke | 登录、低风险自动审批、高风险法务批准、Trace |
| 探索性测试 | 按章程限时自由探索并记录缺陷 | 见第 9 节 |
| 异常/容错测试 | `pytest -m fault`、故障演练 | 模型断连、非法 JSON、无证据输出、文件畸形、依赖失败 |
| 边界测试 | `pytest -m boundary` | 最大文件、恰好阈值、空输入、重复项、随机畸形数据 |

### 功能和接口

- 后端接口错误必须是明确的 4xx/5xx，不允许解析库异常直接泄漏为未分类 500。
- 未授权资源返回 404，已认证但角色不允许的操作返回 403。
- 前端表单在提交前阻止空文件和非法输入，服务端仍再次校验，不能只依赖浏览器。
- 每次缺陷修复须增加至少一个最小回归用例。

### 回归和冒烟

- 每次提交运行后端全套和前端构建；涉及 React 改动必须运行 `npm test`。
- 合并前至少执行 `unit + integration + security + fault + boundary`。
- 发布候选先跑 `-m smoke`；冒烟失败直接停止后续深层测试。
- 权限、知识发布、规则和执行器改动必须重跑全部 security 与 integration 用例。

### 异常与边界

- 随机畸形数据测试使用固定种子，失败可复现；若适配器接受输入，输出必须仍满足规范结构。
- 模型响应分三类：连接失败、非 JSON、有值但无原文证据。三类均不能绕过降级或证据校验。
- 对同一模型输出，缺证据的值降级为 `ambiguous`，不能成为确定性事实。
- 边界值包括大小恰好等于限制、数值恰好等于阈值、空集合、重复项和超长文本。

## 5. 性能测试

自动化测试中的性能用例只防止算法明显退化，不能代替部署环境压测。

| 类型 | 目标 | 执行 |
| --- | --- | --- |
| 微基准/回归 | 计分、分词、Diff 在给定输入量内完成 | `pytest -m performance` |
| 负载测试 | 在预期并发下保持稳定延迟和成功率 | `load_test.py` 阶梯增加并发 |
| 压力测试 | 找到吞吐拐点、数据库锁和超时阈值 | 超过预期并发持续加压 |
| 并发测试 | 多用户同时上传、查询，验证租户不串、无锁崩溃 | 多 Worker 写请求 |
| 稳定性/耐久 | 长时间运行观察内存、连接、延迟增长 | `--duration-seconds` 持续运行 |

对一次性测试环境执行写入型负载：

```bash
UV_CACHE_DIR=/tmp/file-review-uv-cache uv run --no-sync \
  python backend/scripts/load_test.py \
  --base-url http://127.0.0.1:8000 \
  --workers 8 --requests-per-worker 25 --ramp-seconds 2 \
  --confirm-write --json-out /tmp/file-review-load.json
```

压力/耐久示例：

```bash
# 压力：20、50、100 Worker 逐档执行，记录错误率和 p95
python backend/scripts/load_test.py --base-url "$TEST_URL" \
  --workers 20 --requests-per-worker 20 --confirm-write

# 稳定性：20 Worker 持续 30 分钟
python backend/scripts/load_test.py --base-url "$TEST_URL" \
  --workers 20 --requests-per-worker 1 --duration-seconds 1800 --confirm-write
```

初始验收基线（需在目标硬件上用历史数据校准）：

- 冒烟/低风险审查：成功率不低于 99.5%，无 5xx。
- 预期并发下 API 查询 p95 不高于 1 秒；文件审查 p95 按文件大小和模型 SLA 单独确定。
- 30 分钟稳定性运行：无持续内存增长、连接耗尽或延迟逐档恶化。
- 出现跨租户结果、错误放行或人工状态重复任何一次，立即终止性能测试并记为 P0。

当前 `load_test.py` 覆盖负载、并发和耐久。压力测试通过提高 Worker 数执行；数据库连接池、队列堆积和模型超时需要结合外部监控判断。

## 6. 非功能测试

| 类型 | 当前措施 | 生产化补充 |
| --- | --- | --- |
| 安全测试 | Token、越权、管理员边界、自审、路径穿越、宏、ZIP、Trace 脱敏、危险调用静态扫描 | RLS、CSRF、速率限制、依赖漏洞扫描、渗透测试 |
| 兼容性 | 28 个文件/Markdown 格式矩阵、Office/PDF/OCR/编码 | Chromium/Safari/Firefox 页面矩阵、移动设备、PostgreSQL 版本升级 |
| 易用性 | 前端错误提示、键盘可达语义、角色化导航、UAT 清单 | 可用性访谈、任务完成时长、屏幕阅读器实测 |
| 静态测试 | Ruff、TypeScript 编译、源码中禁止动态执行和危险 HTML 注入、构建检查 | SonarQube/Semgrep、镜像和依赖 CVE 扫描 |
| 混沌测试 | 单元级模型断连降级、非法响应、文件损坏 | Compose/Kubernetes 杀实例、断 RabbitMQ/DB/对象存储、网络延迟和分区 |
| 自动化测试 | pytest 标记、Vitest、CI、Docker test/smoke 服务 | 定期性能任务、浏览器 E2E、安全扫描 |

### 安全测试最低范围

- A01 权限控制：用户、租户、管理员、法务、审批人。
- A03 注入：规则 DSL 不执行代码，React 不使用危险 HTML 注入，SQL 使用参数化查询。
- 文件安全：宏、加密、损坏、解压炸弹、路径穿越、未知二进制。
- 数据暴露：Trace 不记录正文，错误不泄露资源存在，下载使用授权接口。
- 发布安全：草稿、私有和团队资料不能进入未授权检索。

### 兼容性矩阵

- 文件：TXT/Markdown/HTML/JSON/CSV/TSV/EML/PDF/DOCX/XLSX/PPTX/图片 OCR/安全 ZIP。
- 数据规模：空、极小、典型、最大值和超限。
- 运行时：Python 3.12、Node.js 22、SQLite 测试与 PostgreSQL 16 Compose。
- 浏览器：Chromium 最新版为主，Safari/Firefox 和 390/1024/1440 宽度在发布候选阶段手工验收。

## 7. 测试标记与命令

`pyproject.toml` 注册了类型标记，单个测试可属于多个维度。

```bash
UV="UV_CACHE_DIR=/tmp/file-review-uv-cache uv run --no-sync"

# 按层次
uv run --no-sync pytest -m unit backend/tests -q
uv run --no-sync pytest -m integration backend/tests -q

# 按专项
uv run --no-sync pytest -m "security or fault" backend/tests -q
uv run --no-sync pytest -m "boundary or performance" backend/tests -q
uv run --no-sync pytest -m smoke backend/tests -q
uv run --no-sync pytest -m regression backend/tests -q
uv run --no-sync pytest -m static backend/tests -q

# 分支覆盖率
uv run --no-sync pytest backend/tests \
  --cov=file_review --cov-branch --cov-report=term-missing --cov-fail-under=70

# React 功能与组件
cd frontend
npm test
npm run test:coverage
npm run build
```

## 8. 测试数据与环境

- 每个 pytest 用例使用独立 `tmp_path` SQLite 和对象目录，不依赖开发库。
- 演示用户覆盖同租户业务用户、法务、审批、管理员和另一租户用户。
- 自动测试只使用合成合同、模板和规则，不包含真实客户信息。
- 系统、负载和混沌测试必须使用明确授权的一次性环境，写入脚本要求 `--confirm-write`。
- 外部模型测试使用 mock；真实模型质量另用脱敏评测集，不放入普通 CI。
- 测试结束验证没有生成文件落在约定临时目录之外。

## 9. 探索性测试章程

每次新功能上线前安排 30–45 分钟时间盒探索，记录 Charter、操作、实际结果、期望、证据和缺陷编号。

| Charter | 风险区域 | 探索提示 |
| --- | --- | --- |
| EXP-01 身份穿越 | URL、下载、Trace | 切换角色、修改 ID、使用旧链接、刷新后退、标签页错位 |
| EXP-02 文件对抗 | 解析器 | 改扩展名、空文件、加密、损坏、超大、特殊编码、宏、嵌套包 |
| EXP-03 工作流竞态 | 人工状态 | 两标签页重复确认、审批后后退、完成时刷新、重复点击 |
| EXP-04 知识可见性 | 团队共享 | 发布前后、不同团队、撤回、同名条目、相似文本探测 |
| EXP-05 降级路径 | 模型/依赖 | 断模型、慢响应、非法 JSON、停止 Trace/数据库/代理 |
| EXP-06 信息呈现 | Diff/证据 | 长文本、多语言、大量条款、定位错位、误导性颜色和文案 |

探索发现即使不能立即修复，也要转成可复现自动用例或列入风险台账。

## 10. 准入、准出与缺陷分级

### 准入

- 静态检查、前端构建通过。
- 数据库和依赖可启动，演示数据初始化成功。
- P0 单元和集成冒烟通过。

### 发布准出

- 单元、集成、安全、容错和边界自动化全部通过。
- React 组件测试和生产构建通过。
- 分支覆盖率不低于 70%，关键授权/计分路径有直接断言。
- 实时系统或 Compose 冒烟通过。
- Alpha UAT 的 P0/P1 场景全部通过，无未解决 P0/P1 缺陷。
- Beta 试用问题已分级，涉及隔离、错误放行或数据丢失的 P0 必须关闭。
- 性能、恢复和监控阈值达到部署环境基线。

### 缺陷级别

- P0：跨租户/越权、敏感数据泄漏、高风险错误自动放行、数据不可恢复、核心流程完全中断。
- P1：主要功能错误、审计缺失、人工状态错误、规则结果明显错误、核心性能严重不达标。
- P2：一般功能/兼容性/体验问题，有可接受替代路径。
- P3：轻微文案、样式或低频增强。

## 11. 自动化与持续集成

- CI 后端：Ruff、分支覆盖率、全部默认 pytest。
- CI 前端：`npm test`、TypeScript 与 Vite 生产构建。
- CI Docker：构建 test 镜像、执行容器内测试、启动整套服务并运行 Compose smoke。
- 实时系统测试和写入型性能脚本不直接对共享环境执行；由部署流水线在独立候选环境调用。
- 测试报告记录 commit、镜像版本、环境、通过/失败/跳过、覆盖率和缺陷链接，避免只保留“本地通过”口头结论。
