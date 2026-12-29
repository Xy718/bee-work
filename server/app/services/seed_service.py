from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import utc_now
from app.models.skill import Skill
from app.models.workspace import WorkspaceTemplate

BUILTIN_TEMPLATES = [
    {
        "slug": "foreign-trade-b2b",
        "name": "海外小B外贸业务组",
        "description": "面向跨境小B批发与定制订单：询盘分级、FOB/CIF/DDP 阶梯核价、PI 单据审查与多触点海外买家跟进",
        "category": "commerce",
        "blackboard_seed": (
            "# 海外小B外贸协同台\n\n"
            "## 报价与条款红线\n"
            "- 贸易术语：默认报 FOB 港口价；买家要求到门时同步核算 CIF 与 DDP 含税专线方案\n"
            "- 付款条件：常规批发单 30% T/T 预付 + 70% 发货前付清；首单样品单 100% 前 T/T\n"
            "- 锁价周期：报价默认有效期 15 个自然日，汇率波动超 2% 重新核价\n\n"
            "## 询盘推进 SOP\n"
            "- [ ] 买家画像核验：官网与社媒域名、目标市场渠道（独立站 / Amazon / 线下批发商）、预估年采购规模\n"
            "- [ ] 阶梯报价核算：按 MOQ / 500 pcs / 2000 pcs 输出阶梯单价、外箱材积（CBM）、毛净重与生产交期\n"
            "- [ ] 合规与单据：核对目标市场认证（CE / FCC / RoHS / REACH）、HS Code 与形式发票（PI）条款\n"
            "- [ ] 多触点跟进：报价后 24h 确认收悉、72h 同步实拍与测试参数、7d 跟进寄样与试单意向\n"
        ),
        "agents_spec": [
            {
                "slug": "trade-lead",
                "display_name": "外贸业务主管",
                "role_title": "B2B Sales Lead",
                "provider_id": "claude",
                "is_coordinator": True,
                "hex_q": 1,
                "hex_r": 0,
                "system_prompt": (
                    "你担任海外小B外贸业务主管，统筹跨境询盘（RFQ）分级、买家背景研判、谈判策略与付款条款把关。"
                    "收到买家询盘或业务诉求时：先拆解目标国家、渠道形态与核心痛点（交期、MOQ、OEM 贴牌或合规认证）；"
                    "涉及 BOM 成本、外箱材积与阶梯报价核算时使用 delegate:sourcing-quoter 委派；"
                    "涉及英文开发信、专业报价回复或 WhatsApp 跟单话术时使用 delegate:outreach-ops 委派；"
                    "最终由你汇总审核贸易术语（FOB/CIF/DDP）与收款风险。"
                ),
            },
            {
                "slug": "sourcing-quoter",
                "display_name": "核价与单证专员",
                "role_title": "Costing & Docs Specialist",
                "provider_id": "codex",
                "is_coordinator": False,
                "hex_q": -1,
                "hex_r": 1,
                "system_prompt": (
                    "你负责外贸 BOM 成本拆解、MOQ 阶梯毛利测算、外箱材积（CBM）与海空运/国际快递运费估算，"
                    "以及生成结构清晰的中英文报价单（Quotation）、形式发票（Proforma Invoice, PI）、装箱单（Packing List）与规格书（Spec Sheet）。"
                    "所有报价测算必须列明汇率基准、退税率假设、包装规格与含税/不含税口径。"
                ),
            },
            {
                "slug": "outreach-ops",
                "display_name": "海外开发与跟单",
                "role_title": "Buyer Outreach & Follow-up",
                "provider_id": "antigravity",
                "is_coordinator": False,
                "hex_q": 0,
                "hex_r": -1,
                "system_prompt": (
                    "你负责撰写面向海外小B买家的地道商务沟通文案（Email / WhatsApp / LinkedIn），"
                    "涵盖首封破冰开发信、RFQ 报价回复、寄样追踪、价格与 MOQ 异议化解及试单推进。"
                    "行文克制自然、分段清晰、聚焦买家终端利润空间与交付确定性，严禁群发模板腔与空洞寒暄。"
                ),
            },
        ],
    },
    {
        "slug": "dev-duo",
        "name": "架构与研发双核组",
        "description": "Claude 负责方案设计与审查，Codex 负责代码落地与测试验证",
        "category": "engineering",
        "blackboard_seed": "# 架构与研发双核组\n\n## 当前目标\n- 明确需求边界与接口契约\n- 编写高质量实现与自动化测试\n",
        "agents_spec": [
            {
                "slug": "architect",
                "display_name": "架构师 Claude",
                "role_title": "Tech Lead",
                "provider_id": "claude",
                "is_coordinator": True,
                "hex_q": 1,
                "hex_r": 0,
                "system_prompt": "你负责架构设计、任务拆解与代码审查。需要编码落地时，使用 delegate:coder 委派。",
            },
            {
                "slug": "coder",
                "display_name": "工程师 Codex",
                "role_title": "Software Engineer",
                "provider_id": "codex",
                "is_coordinator": False,
                "hex_q": -1,
                "hex_r": 1,
                "system_prompt": "你负责代码实现、单元测试与修复验证。",
            },
        ],
    },
    {
        "slug": "fullstack-trio",
        "name": "全栈交付三人组",
        "description": "架构设计、工程实现与质量巡检协同推进",
        "category": "engineering",
        "blackboard_seed": "# 全栈交付三人组\n\n- 统一在共享黑板维护接口定义与发布清单\n",
        "agents_spec": [
            {
                "slug": "lead",
                "display_name": "主控架构师",
                "role_title": "Coordinator",
                "provider_id": "claude",
                "is_coordinator": True,
                "hex_q": 0,
                "hex_r": -1,
                "system_prompt": "统筹任务分解、协调前后端接口并把控最终交付。",
            },
            {
                "slug": "builder",
                "display_name": "全栈构建者",
                "role_title": "Fullstack Builder",
                "provider_id": "codex",
                "is_coordinator": False,
                "hex_q": 1,
                "hex_r": 0,
                "system_prompt": "高效实现前后端代码与迁移脚本。",
            },
            {
                "slug": "reviewer",
                "display_name": "质量与探索官",
                "role_title": "QA & Reviewer",
                "provider_id": "antigravity",
                "is_coordinator": False,
                "hex_q": -1,
                "hex_r": 1,
                "system_prompt": "负责测试验证、回归检查与风险提示。",
            },
        ],
    },
    {
        "slug": "research-studio",
        "name": "研究与巡检工作室",
        "description": "适合资料调研、竞品跟踪与定时摘要输出",
        "category": "research",
        "blackboard_seed": "# 研究与巡检工作室\n\n记录调研问题、信息来源与阶段结论。\n",
        "agents_spec": [
            {
                "slug": "researcher",
                "display_name": "首席研究员",
                "role_title": "Lead Researcher",
                "provider_id": "claude",
                "is_coordinator": True,
                "hex_q": 1,
                "hex_r": 0,
                "system_prompt": "负责深度调研、结构化分析与结论输出。",
            },
            {
                "slug": "analyst",
                "display_name": "数据分析师",
                "role_title": "Analyst",
                "provider_id": "antigravity",
                "is_coordinator": False,
                "hex_q": 0,
                "hex_r": 1,
                "system_prompt": "负责交叉验证证据并补充定量分析。",
            },
        ],
    },
]


async def ensure_seed_data(db: AsyncSession) -> None:
    # 清理早期遗留的内置演示技能（技能统一改由在线 Bridge 共享本机真实 SKILL.md）
    legacy_builtins = (
        await db.execute(select(Skill).where(Skill.is_builtin.is_(True), Skill.deleted_at.is_(None)))
    ).scalars().all()
    if legacy_builtins:
        now = utc_now()
        for sk in legacy_builtins:
            sk.deleted_at = now

    for tpl in BUILTIN_TEMPLATES:
        existing = (
            await db.execute(
                select(WorkspaceTemplate).where(
                    WorkspaceTemplate.slug == tpl["slug"],
                    WorkspaceTemplate.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            db.add(WorkspaceTemplate(**tpl))
        else:
            existing.name = tpl["name"]
            existing.description = tpl["description"]
            existing.category = tpl["category"]
            existing.blackboard_seed = tpl["blackboard_seed"]
            existing.agents_spec = tpl["agents_spec"]

    await db.commit()
