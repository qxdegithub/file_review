# 大白话代码规范：短、清楚、好改

代码简洁不是把字挤在一起，也不是把所有东西塞进一个文件。这里的标准是：

> **别人第一次打开，就知道这段代码管什么；改一个需求，只需要动一两处；坏了以后，能只测这一小块。**

## 1. 先记住六句话

1. **一个函数只管一件事。** 取名能说清楚它干什么，通常就不会太长。
2. **API 像前台。** 负责收参数、查权限、返回结果；复杂业务放到对应模块。
3. **规则像表格。** 能用数据描述，就不要写一层套一层的 `if`。
4. **前后端先把类型写清楚。** 字段叫什么、可不可空、旧数据有没有这个字段，都要明确。
5. **页面拆成小块。** 一个组件别同时干加载、计算、五块布局和所有按钮。
6. **改功能就补测试。** 测试写“用户输入什么、系统给什么结果”，不要只测私有变量。

## 2. 新代码放哪里

| 要做的事 | 放哪里 | 不要放哪里 |
| --- | --- | --- |
| 文件识别和解析 | `parsing.py` | React 页面 |
| 合同字段归一化 | `clauses.py` | `workflow.py` 大函数里 |
| 一条新风险规则 | `seed.py` 规则数据 + `rules.py` 操作符 | 写死在某个页面 |
| 新的处理步骤 | `workflow.py` 独立节点 | 多个 `if` 堆在 `create_app` |
| 鉴权和资源隔离 | `security.py`、`access.py` | 前端隐藏按钮 |
| API 参数和响应 | `api.py` 薄路由 + Pydantic 模型 | 在前端复制一套业务规则 |
| 页面展示 | `frontend/src/components/` | `App.tsx` 中越写越长 |
| 回归样例 | `backend/tests/`、`frontend/src/test/` | 只在文档里写“应该没问题” |

## 3. 示例一：小函数 + 映射表，代替大段 `if`

### 不推荐

```python
def normalize_clause(kind: str, text: str):
    if kind == "payment":
        # 20 行付款逻辑
        ...
    elif kind == "liability":
        # 20 行责任逻辑
        ...
    elif kind == "ip":
        # 20 行知识产权逻辑
        ...
    elif kind == "renewal":
        ...
    # 以后每加一种条款，这个函数继续变长
```

问题：函数会越来越长；改付款时容易碰坏责任条款；测试也只能整块测。

### 推荐

```python
def _normalize_payment(text: str) -> dict:
    match = re.search(r"(\d+)(?:个)?(?:工作)?(?:日|天)", text)
    return {
        "payment_days": int(match.group(1)) if match else None,
        "payment_trigger": "invoice_received" if "发票" in text else "unknown",
    }


def _normalize_liability(text: str) -> dict:
    if "无限责任" in text:
        cap = "unlimited"
    elif "责任上限" in text:
        cap = "contract_amount"
    else:
        cap = "unknown"
    return {"liability_cap": cap}


NORMALIZERS = {
    "payment": _normalize_payment,
    "liability": _normalize_liability,
}


def normalize_clause(clause_type: str, text: str) -> dict:
    normalizer = NORMALIZERS.get(clause_type)
    return normalizer(text) if normalizer else {}
```

好处：

- 改付款只看 `_normalize_payment`。
- 新增条款只需加一个小函数和一行映射。
- 每个函数都能单独写测试。

项目中的真实示例见 `backend/src/file_review/clauses.py`。

## 4. 示例二：规则用数据写，不用一长串 `if`

### 不推荐

```python
if "无限责任" in text:
    findings.append({
        "rule_code": "LEGAL-LIAB-001",
        "severity": "critical",
        "gate_required": True,
        "suggestion": "改成合同总金额……",
    })

if "保证收益" in text:
    findings.append({
        "rule_code": "LEGAL-PAY-009",
        "severity": "critical",
        "gate_required": True,
        "suggestion": "删除保证收益……",
    })
```

同样字段重复很多次，改编号或严重程度容易漏。

### 推荐

```python
BUILTIN_CONTRACT_RULES = (
    {
        "code": "LEGAL-LIAB-001",
        "name": "无限责任",
        "severity": "critical",
        "gate_required": True,
        "compiled": {
            "op": "clause_equals",
            "clause_type": "liability",
            "field": "liability_cap",
            "value": "unlimited",
        },
        "recommendation": "建议将累计责任上限约定为合同总金额。",
    },
)
```

执行引擎只认 `op`，规则内容由数据描述。新增普通规则通常不用改整个工作流。

## 5. 示例三：API 路由保持薄

### 不推荐

```python
@app.post("/api/reviews")
def create_review(...):
    # 读文件
    # 解析字段 JSON
    # 查父版本权限
    # 创建文档
    # 调工作流
    # 计算风险
    # 写审计
    # 返回几十个字段
```

所有逻辑都挤在路由里，换一个入口就无法复用，也很难单独测。

### 推荐

```python
class BadCaseCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=2)
    source_review_id: str | None = None


@app.post("/api/bad-cases", status_code=201)
def create_bad_case(
    body: BadCaseCreate,
    principal: Principal = Depends(_principal),
    session: Session = Depends(_db),
):
    item = create_bad_case(
        session=session,
        principal=principal,
        title=body.title,
        description=body.description,
        source_review_id=body.source_review_id,
    )
    session.commit()
    return to_bad_case_response(item)
```

路由只做三件事：接参数、调函数、返回结果。权限和业务细节由下层函数负责。

## 6. 示例四：React 页面拆成“加载、显示、操作”

### 不推荐

```tsx
export function Page() {
  // 200 行组件：请求、排序、表单、表格、弹窗、按钮全在一起
}
```

### 推荐

```tsx
type BadCase = {
  id: string;
  title: string;
  status: "open" | "resolved";
};

async function loadBadCases(): Promise<BadCase[]> {
  const result = await api<{ items: BadCase[] }>("/api/bad-cases");
  return result.items;
}

export function BadCaseList({
  items,
  onResolve,
}: {
  items: BadCase[];
  onResolve: (id: string) => void;
}) {
  if (items.length === 0) return <EmptyState title="暂无记录" />;

  return (
    <div>
      {items.map((item) => (
        <BadCaseRow key={item.id} item={item} onResolve={onResolve} />
      ))}
    </div>
  );
}
```

页面按“加载数据”“显示列表”“处理操作”拆开。以后改按钮只动行组件，改接口只动加载函数。

## 7. 示例五：测试只验证一个行为

```python
def test_unlimited_liability_is_critical():
    clause = extract_one_clause("乙方对任何损失承担无限责任。")

    assert clause["clause_type"] == "liability"
    assert clause["normalized"] == {"liability_cap": "unlimited"}
    assert run_rule("LEGAL-LIAB-001", clause)["status"] == "hit"
```

这个测试一眼能看出：输入什么、经过哪一步、应该得到什么。不要在一个测试里把上传、登录、审批、下载、数据库迁移全部混在一起。

## 8. 代码长短的实际标准

- 普通函数尽量控制在 **40～60 行**，超过时先看能不能拆成两个有名字的小步骤。
- 圈复杂度尽量不超过 **12**；新增模块必须满足。
- 一个函数只返回一种稳定的数据形状，不今天返回字符串、明天返回 tuple。
- 常量、错误码和规则编号集中定义，不在多处复制字符串。
- 禁止把代码压成一行追求“文件短”；可读性优先。
- 旧的大函数不要求一次全重写，但**碰到哪个就拆哪个**，并且先补回归测试。

可以检查单个模块的复杂度：

```bash
.venv/bin/ruff check --select C901 \
  --config 'lint.mccabe.max-complexity = 12' \
  backend/src/file_review/clauses.py
```

## 9. 提交前六问

1. 新人能不能只看函数名就知道它干什么？
2. 改这个功能要不要打开五个不相关文件？
3. 规则编号、阈值、建议是不是散落在多处？
4. 有没有为了少写几行，把不同逻辑塞进一个函数？
5. 权限和跨租户场景是否由服务端检查？
6. 是否补了能复现需求的自动测试？

有一项答不上来，就先整理代码，不要急着加功能。
