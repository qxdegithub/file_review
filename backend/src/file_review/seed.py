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
