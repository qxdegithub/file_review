from __future__ import annotations

from sqlalchemy import func, select

from .config import Settings
from .db import Database
from .knowledge import create_knowledge, publish_knowledge
from .models import Membership, RuleDefinition, User
from .observability import new_trace_id
from .rules import SEVERITY_POINTS, compile_requirement
from .security import Principal, hash_password
from .storage import LocalArtifactStore

DEMO_PASSWORD = "demo-password"

DEMO_USERS = [
    ("alice@demo.local", "Alice · 业务上传人", "demo", "user", "demo"),
    ("bob@demo.local", "Bob · 同租户其他用户", "demo", "user", "demo"),
    ("reviewer@demo.local", "Rita · 法务审核员", "demo", "legal_reviewer", "legal"),
    ("dana@demo.local", "Dana · 审批人", "demo", "approver", "approval"),
    ("admin@demo.local", "Ada · 知识与规则管理员", "demo", "admin", "governance"),
    ("mallory@other.local", "Mallory · 其他租户", "other", "user", "other"),
]

CONTRACT_TEMPLATE = """合同模板（通用版）

甲方（委托方）：【甲方名称】

乙方（受托方）：【乙方名称】

第一条 服务内容
乙方按照双方确认的工作范围提供专业服务，未经甲方书面同意不得擅自变更服务范围。

第二条 付款安排
甲方应在收到合法有效发票后三十个工作日内支付服务费用，具体金额以验收结果为准。

第三条 保密义务
双方对履约过程中知悉的商业秘密和个人信息承担保密义务，未经披露方书面同意不得向第三方披露。

第四条 知识产权
双方在合同签署前已有的知识产权归原权利人所有；履行合同新产生的成果归属应由双方书面约定。

第五条 违约责任
任何一方违反合同约定造成损失的，应承担相应违约责任；责任范围应遵循可预见原则。

第六条 争议解决
因本合同引起的争议，双方应先行协商；协商不成的，提交有管辖权的人民法院处理。"""

POLICY_PLAYBOOK = """合同风险审核规范

1. 禁止承诺保证收益或保本保收益。此类表述可能构成误导性承诺，应删除并由法务复核。
2. 禁止约定无限责任、放弃全部抗辩或明显不合理的单方免责。发现时须由法务复核。
3. 合同应当包含违约责任、争议解决、保密和知识产权条款，并核对付款期限与验收条件。
4. 责任限制应遵循可预见原则；免除故意或重大过失责任的条款不得通过自动审批。
5. 涉及个人信息、敏感商业信息时，应限制处理目的并明确保密义务。"""

REVIEW_HANDBOOK = """法务复核手册

高风险包括保证收益、无限责任、明显单方免责、重大遗漏和阻断性规则无法判断。高风险必须由法务人员人工确认。
建议措辞应保留商业目的，采用可验证、可执行、责任边界明确的表述。
审核员确认误报必须记录理由；重新计分不得覆盖原始结果。"""

CRITERION_PAYMENT = "付款安排应当清晰、公平合理，付款条件与验收结果能够对应。"

BUILTIN_CONTRACT_RULES: tuple[dict, ...] = (
    {
        "code": "LEGAL-PAY-001",
        "name": "LEGAL-PAY-001 付款周期超过90天",
        "category": "payment",
        "severity": "high",
        "gate_required": True,
        "requirement": "付款周期不得超过90天，超过时须由法务复核。",
        "compiled": {"op": "clause_numeric_gt", "clause_type": "payment", "field": "payment_days", "value": 90},
    },
    {
        "code": "LEGAL-PAY-002",
        "name": "LEGAL-PAY-002 付款周期超过60天",
        "category": "payment",
        "severity": "medium",
        "gate_required": False,
        "requirement": "付款周期超过公司标准60天时应提示业务确认。",
        "compiled": {"op": "clause_numeric_between", "clause_type": "payment", "field": "payment_days", "minimum": 61, "maximum": 90},
    },
    {
        "code": "LEGAL-PAY-003",
        "name": "LEGAL-PAY-003 付款绑定最终客户验收",
        "category": "payment",
        "severity": "high",
        "gate_required": True,
        "requirement": "付款条件不得绑定不可控的最终客户验收。",
        "compiled": {"op": "clause_equals", "clause_type": "payment", "field": "payment_trigger", "value": "final_customer_acceptance"},
    },
    {
        "code": "LEGAL-LIAB-001",
        "name": "LEGAL-LIAB-001 无限责任",
        "category": "liability",
        "severity": "critical",
        "gate_required": True,
        "requirement": "原则上不得约定无限责任。",
        "compiled": {"op": "clause_equals", "clause_type": "liability", "field": "liability_cap", "value": "unlimited"},
    },
    {
        "code": "LEGAL-IP-001",
        "name": "LEGAL-IP-001 背景知识产权转让给客户",
        "category": "intellectual_property",
        "severity": "critical",
        "gate_required": True,
        "requirement": "背景知识产权不得自动转让给客户。",
        "compiled": {"op": "clause_equals", "clause_type": "ip", "field": "background_ip_owner", "value": "customer"},
    },
    {
        "code": "LEGAL-IP-002",
        "name": "LEGAL-IP-002 要求交付源代码或算法",
        "category": "intellectual_property",
        "severity": "critical",
        "gate_required": True,
        "requirement": "原则上不得承诺交付全部源代码或底层算法。",
        "compiled": {"op": "clause_boolean", "clause_type": "ip", "field": "source_code_delivery", "value": True},
    },
    {
        "code": "LEGAL-RENEW-001",
        "name": "LEGAL-RENEW-001 长期自动续约",
        "category": "renewal",
        "severity": "high",
        "gate_required": True,
        "requirement": "自动续约超过合理期限时应由法务复核。",
        "compiled": {"op": "clause_numeric_gt", "clause_type": "renewal", "field": "renewal_months", "value": 35},
    },
    {
        "code": "LEGAL-TERM-001",
        "name": "LEGAL-TERM-001 客户单方解除权",
        "category": "termination",
        "severity": "high",
        "gate_required": True,
        "requirement": "仅客户享有单方解除权时须由法务复核。",
        "compiled": {"op": "clause_boolean", "clause_type": "termination", "field": "unilateral_termination_customer_only", "value": True},
    },
    {
        "code": "LEGAL-JUR-001",
        "name": "LEGAL-JUR-001 仅约定客户所在地管辖",
        "category": "jurisdiction",
        "severity": "medium",
        "gate_required": False,
        "requirement": "仅约定客户所在地管辖时应提示调整。",
        "compiled": {"op": "clause_equals", "clause_type": "jurisdiction", "field": "jurisdiction", "value": "customer_location"},
    },
    *(
        {
            "code": f"LEGAL-MISSING-{clause_type.upper()}",
            "name": f"LEGAL-MISSING-{clause_type.upper()} 缺少必备{upper_label}条款",
            "category": "required_clause",
            "severity": "medium",
            "gate_required": False,
            "requirement": f"合同必须包含{upper_label}条款。",
            "compiled": {"op": "clause_missing", "clause_type": clause_type, "label": upper_label},
        }
        for clause_type, upper_label in (
            ("payment", "付款"),
            ("liability", "责任限制"),
            ("ip", "知识产权"),
            ("jurisdiction", "争议解决"),
        )
    ),
)

BUILTIN_RECOMMENDATIONS = {
    "LEGAL-PAY-001": "建议将付款周期调整为收到合法有效发票后不超过60日，避免绑定最终客户验收。",
    "LEGAL-PAY-002": "建议将付款周期缩短至60日以内，并保留明确的付款起算条件。",
    "LEGAL-PAY-003": "建议改为甲方自身验收或收到合法有效发票后付款，不再绑定最终客户验收。",
    "LEGAL-LIAB-001": "建议将累计责任上限约定为合同总金额，故意或重大过失等例外由法务单独确认。",
    "LEGAL-IP-001": "建议明确双方背景知识产权归原权利人所有，仅授予履行合同所必要的使用许可。",
    "LEGAL-IP-002": "建议删除全部源代码或底层算法交付义务；确有需要时由法务和技术负责人专项审批。",
    "LEGAL-RENEW-001": "建议改为合同到期后由双方书面确认续约，或缩短自动续约周期并设置明确通知窗口。",
    "LEGAL-TERM-001": "建议增加对等的终止权、提前通知义务及合理的结算安排。",
    "LEGAL-JUR-001": "建议改为我方所在地或双方均可接受的中立争议解决地。",
}


def seed_builtin_rule_catalog(db: Database) -> None:
    """Idempotently add versioned built-in contract rules to existing demo databases."""
    with db.session_factory() as session:
        admin = session.scalar(select(User).where(User.email == "admin@demo.local"))
        if not admin:
            return
        existing_names = set(
            session.scalars(
                select(RuleDefinition.name).where(
                    RuleDefinition.tenant_id == "demo",
                    RuleDefinition.owner_id == admin.id,
                )
            )
        )
        for item in BUILTIN_CONTRACT_RULES:
            if item["name"] in existing_names:
                continue
            definition = {
                **item["compiled"],
                "code": item["code"],
                "evaluation_scope": "clause",
                "recommendation": BUILTIN_RECOMMENDATIONS.get(
                    item["code"],
                    "建议按公司标准条款补充或调整该条款，并由法务确认具体措辞。",
                ),
            }
            session.add(
                RuleDefinition(
                    tenant_id="demo",
                    owner_id=admin.id,
                    name=item["name"],
                    category=item["category"],
                    requirement=item["requirement"],
                    compiled=definition,
                    kind="deterministic",
                    severity=item["severity"],
                    points=SEVERITY_POINTS[item["severity"]],
                    gate_required=item["gate_required"],
                    scope="tenant",
                    status="published",
                    version=1,
                    published_at=func.now(),
                )
            )
        session.commit()


def seed_demo(db: Database, store: LocalArtifactStore, settings: Settings) -> None:
    if not settings.seed_demo:
        return
    with db.session_factory() as session:
        if session.scalar(select(func.count()).select_from(User)):
            return
        users: dict[str, User] = {}
        for email, name, tenant, role, team in DEMO_USERS:
            user = User(
                email=email,
                display_name=name,
                password_hash=hash_password(DEMO_PASSWORD),
            )
            session.add(user)
            session.flush()
            session.add(
                Membership(
                    user_id=user.id,
                    tenant_id=tenant,
                    role=role,
                    team=team,
                )
            )
            users[email] = user
        admin = users["admin@demo.local"]
        principal = Principal(
            user_id=admin.id,
            email=admin.email,
            display_name=admin.display_name,
            tenant_id="demo",
            roles=("admin",),
            team="governance",
        )
        session.commit()

        template = create_knowledge(
            session,
            store,
            principal,
            title="通用合同模板",
            kind="template",
            category="合同/通用",
            tags=["合同", "通用"],
            scope="tenant",
            content=CONTRACT_TEMPLATE,
            trace_id=new_trace_id(),
        )
        publish_knowledge(session, principal, template.id, trace_id=new_trace_id())
        policy = create_knowledge(
            session,
            store,
            principal,
            title="合同风险审核规范",
            kind="policy",
            category="规范/合同",
            tags=["合同", "风险"],
            scope="tenant",
            content=POLICY_PLAYBOOK,
            trace_id=new_trace_id(),
        )
        publish_knowledge(session, principal, policy.id, trace_id=new_trace_id())
        handbook = create_knowledge(
            session,
            store,
            principal,
            title="法务复核手册",
            kind="handbook",
            category="手册/合同",
            tags=["合同", "法务"],
            scope="tenant",
            content=REVIEW_HANDBOOK,
            trace_id=new_trace_id(),
        )
        publish_knowledge(session, principal, handbook.id, trace_id=new_trace_id())

        seeded_rules = [
            ("禁止保证收益", "合同中禁止出现“保证收益”“保本保收益”", "收益承诺", "critical", True),
            ("禁止无限责任", "合同中禁止出现“无限责任”“承担全部责任”", "责任边界", "high", True),
            ("必备条款完整性", "合同必须包含“违约责任”“争议解决”", "必备条款", "high", True),
            ("敏感联系方式", "文件中不得出现电子邮箱", "数据保护", "medium", False),
            ("付款安排合理性", CRITERION_PAYMENT, "付款条款", "medium", False),
        ]
        for name, requirement, category, severity, gate in seeded_rules:
            compiled = compile_requirement(requirement, severity)
            session.add(
                RuleDefinition(
                    tenant_id="demo",
                    owner_id=admin.id,
                    name=name,
                    category=category,
                    requirement=requirement,
                    compiled=compiled.definition,
                    kind=compiled.kind,
                    severity=severity,
                    points=SEVERITY_POINTS[severity],
                    gate_required=gate,
                    scope="tenant",
                    status="published",
                    version=1,
                    published_at=func.now(),
                )
            )
        session.commit()
