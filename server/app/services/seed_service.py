from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import utc_now
from app.models.skill import Skill
from app.models.workspace import WorkspaceTemplate

BUILTIN_SKILLS = [
    {
        "slug": "code-review",
        "name": "代码审查规范",
        "description": "针对变更 Diff 进行安全性、边界条件与可维护性审查",
        "category": "engineering",
        "content_md": "---\nname: code-review\ndescription: Review diffs for correctness, security, and maintainability\n---\n\n# Code Review Guidelines\n- Check edge cases, error handling, and input validation.\n- Verify tests cover new behavior.\n- Report concrete file paths and line numbers.\n",
    },
    {
        "slug": "test-driven-fix",
        "name": "测试驱动修复",
        "description": "先复现问题并补齐回归测试，再修复根因并验证全量通过",
        "category": "engineering",
        "content_md": "---\nname: test-driven-fix\ndescription: Reproduce bugs with a failing test before fixing\n---\n\n# Test-Driven Fix\n1. Write or run a minimal test reproducing the bug.\n2. Fix the root cause cleanly.\n3. Re-run the full relevant test suite.\n",
    },
    {
        "slug": "daily-digest",
        "name": "工作区巡检摘要",
        "description": "汇总工作区当前黑板目标、任务进度与阻塞项",
        "category": "operations",
        "content_md": "---\nname: daily-digest\ndescription: Summarize workspace objectives, tasks, and blockers\n---\n\n# Daily Digest\nSummarize completed tasks, active risks, and next concrete actions.\n",
    },
]

BUILTIN_TEMPLATES = [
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

    await db.commit()
