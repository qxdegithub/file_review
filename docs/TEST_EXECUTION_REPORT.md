# 测试执行报告

执行日期：2026-12-24  
分支：`codex/test-taxonomy-suite`  
环境：macOS arm64、Python 3.12.15、Node.js 24（前端构建兼容目标 Node 22）、SQLite 临时测试库

## 1. 自动化测试

| 套件 | 命令 | 结果 |
| --- | --- | --- |
| 后端默认全套 | `pytest backend/tests -q` | 82 passed，1 skipped |
| 单元测试筛选 | `pytest -m unit backend/tests -q` | 47 passed |
| 集成测试筛选 | `pytest -m integration backend/tests -q` | 19 passed |
| 性能/容错/静态筛选 | `pytest -m "performance or fault or static"` | 6 passed |
| 冒烟测试筛选 | `pytest -m smoke backend/tests -q` | 3 passed，1 skipped（实时系统按环境启用） |
| 真实服务黑盒系统测试 | `SYSTEM_BASE_URL=http://127.0.0.1:8011 pytest backend/tests/test_system_live.py -q` | 1 passed |
| 后端分支覆盖率 | `pytest --cov=file_review --cov-branch` | 总覆盖率 88.11% |
| React 组件与功能 | `npm test` | 5 files，10 passed |
| React 覆盖率 | `npm run test:coverage` | 语句 62.69%，分支 51.05%，函数 55.50% |
| 前端生产构建 | `npm run build` | TypeScript 与 Vite 通过 |
| Python 静态检查 | `ruff check backend/src backend/tests` | 通过 |

默认跳过的 1 项是实时系统测试，只有在显式设置 `SYSTEM_BASE_URL`、确认目标为一次性测试环境后执行，避免普通单元回归写入共享服务。

## 2. 黑盒系统验证

对独立进程的真实 FastAPI 服务执行：

1. 健康检查成功。
2. Alice 上传含“保证收益”“无限责任”的合同，返回高风险和 `legal_review`。
3. Bob 访问同一审查和 Trace 均返回 404。
4. Reviewer 能看到法务任务、下载 Markdown。
5. Alice 查询到包含至少 10 个 Span 的完整 Trace。
6. Reviewer 填写理由批准，任务进入 `approval_pending`。
7. Reviewer 后续访问返回 404，Alice 仍能查看最终状态。

结果：真实 HTTP 链路通过，证明这些验证不依赖 TestClient 内部调用。

## 3. 并发/负载驱动冒烟

使用临时 SQLite API 执行 2 Worker × 2 请求的小规模并发冒烟，仅用于验证并发驱动、认证和写入路径可用，不代表生产容量。

| 指标 | 实测 |
| --- | ---: |
| 总请求 | 4 |
| 成功 / 失败 | 4 / 0 |
| 耗时 | 0.161 s |
| 吞吐 | 24.882 req/s |
| 平均延迟 | 54.01 ms |
| P50 | 16.90 ms |
| P95 | 118.23 ms |

真实负载、压力和耐久测试应指向 PostgreSQL 测试环境并按 [TEST_STRATEGY.md](TEST_STRATEGY.md) 执行，记录目标硬件、数据集、模型端点和外部监控。

## 4. 本轮测试发现并修复

- 随机畸形 CSV 可触发 `_csv.Error`，产生未分类异常；解析适配器现统一转换为 `ParseError`，API 返回可理解的 422。
- 模型连接失败和非 JSON 输出验证了本地抽取降级；模型返回无原文证据的值会被降级为 `ambiguous`。
- 危险调用静态扫描确认后端源码无 `eval`/`exec`、`pickle.loads`，React 源码无 `dangerouslySetInnerHTML`。
- 前端补充了提示消息的 `role=status`，使法务操作结果可被辅助技术识别，并由组件测试验证。
- 新建字段方案时审计事件早于资源 ID flush，触发 `resource_id` 非空约束；现在先 flush 获取 ID，再写入审计事件，并有私有性和上传复用回归用例。

## 5. 当前未在普通 CI 自动执行的专项

- 长时间稳定性和超过预期流量的压力测试。
- 多浏览器真实设备测试与屏幕阅读器验收。
- Chaos/故障演练：停止数据库、队列、模型、对象存储和 Service 实例。
- Beta 外部用户试用与业务指标确认。
- SonarQube、Semgrep、镜像和依赖 CVE 扫描。

这些项目的执行步骤、门槛和责任人分别列在测试策略与 UAT 方案中，落地后应补充新的执行报告。
