"""数据模型契约测试：代码里的表必须与主规格 §11.2 完全一致。"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from sqlalchemy import inspect

from flux.db.session import create_engine
from flux.models import Base

BACKEND_ROOT = Path(__file__).resolve().parents[1]

# 主规格 §11.2 表清单（裁决 A13 已把 agent_logs 并入 agent_execution_logs）
SPEC_TABLES = {
    "users",
    "provider_accounts",
    "organizations",
    "organization_members",
    "agents",
    "agent_skills",
    "agent_execution_logs",
    "projects",
    "project_memory",
    # 结构化项目记忆笔记表（主题化 Wiki 索引 + Grounded Dreaming 离线整理）。
    "project_memory_notes",
    "tasks",
    "virtual_changes",
    "connectors",
    "connector_logs",
    "usage_records",
    # §11.2 之外的新增表：官方套餐额度快照（计费 P0）。
    # 官方接口只给套餐总量、没有任务归因，快照负责把百分比钉在时间轴上用于对账与闸门判定。
    "usage_snapshots",
    # §11.2 之外的新增表：MCP 能力面的鉴权凭据（目标架构 §3.2）。
    # 它不是业务实体，因此不入主规格表清单，但必须与其余表一样受本文件全部约束。
    "agent_tokens",
    # §11.2 之外的新增表：Solo 任务执行中心的对话消息（任务消息/步骤落库）。
    # 会话数据依附于任务，删除任务即级联清理，同样受本文件全部约束。
    "task_messages",
    "task_pending_messages",
    # §11.2 之外的新增表：Artifacts 页面 / 文档成品（默认私有，设计稿仍由 Luma 持有）。
    # 与 task_messages 分离：成品有自己的版本与正文，对话里只落一张引用卡片。
    "artifacts",
    # Artifacts 对齐 Claude Code：每次正文 / 元数据写入的完整快照，与资产元数据。
    # 资产实体文件落 uploads 目录；删除产物时两表随 artifacts 级联清理。
    "artifact_versions",
    "artifact_assets",
    # §11.2 之外的新增表：DSH Agent Run 的生命周期权威记录（修复方案 §2.2）。
    # Run 状态、心跳、进程归属（pid/pgid/owner_pid）落库，重启与多实例共享同库时可对账。
    "agent_runs",
    # §11.2 之外的新增表：本机 CLI Agent 的发现与接入状态（最终方案 §3.2 / §4）。
    # 与 agents 表（身份/权限）分离：这里只记"装没装、哪个版本、接没接入"。
    "agent_installations",
    # §11.2 之外的新增表：三层记忆的 User / Environment 层（批次② §4.2）。
    # Project 层复用 project_memory（Project Brain）；本表同样受本文件全部约束。
    "memories",
    # §11.2 之外的新增表：能力导入注册表（批次③ §5）。
    # 同一 (kind, name) 唯一，fingerprint 判定 unchanged / keep / replace。
    "imported_capabilities",
    # §11.2 之外的新增表：Apply 事务日志（P0-1 崩溃恢复；P1-2 整批回滚的分组依据）。
    # 一行 = 一次 apply_many，必须在任何磁盘操作之前落库，重启后据此对账。
    "apply_batches",
    # §11.2 之外的新增表：终端会话与终端事件（Agent Terminal Console §6 / §8）。
    # 会话是"观察 + 控制"的载体，事件按会话内单调 seq 落库以支持历史恢复与 SSE 重连。
    "terminal_sessions",
    "terminal_events",
    # FLUX_CONTEXT_MECHANISM §3.3 / §3.5 的上下文机制最小闭环。
    # context_steps 是压缩 / 检索 / 原子事实的最小单元（有意用自增整数主键，
    # 见 flux/models/context.py 的说明）；context_blobs 是内容寻址原文库
    # （sha256 去重 + zstd/lzma 无损压缩）。
    "context_steps",
    "context_handoff_refs",
    "context_run_inputs",
    "context_blobs",
    # FLUX_CONTEXT_MECHANISM §7.2 的反向索引：文件 / 命令 / URL / 错误关键字 → step_id。
    # 正向 fetch 需要 id，而接管 agent 手里往往只有线索；没有本表回看通道等于没有入口。
    "context_step_tokens",
    # FLUX_CONTEXT_MECHANISM §4.4 的验证账本：一行 = 一次"某指纹在某类断言上被验证"。
    # 派生数据（记的是别人验证的结论），随会话级联删除；自增整数主键，理由见
    # flux/models/context.py 的 ContextVerification 说明。
    "context_verifications",
    # FLUX_CONTEXT_MECHANISM §10.1 的脱敏映射表：占位符 → 被换下来的原文，值单独加密。
    # 本表本身敏感，随会话级联删除（§8.2 / §13-5）。
    "context_redactions",
    # 密钥库：Agent 模型通道的 API Key（加密落库，明文不出接口）。与其余表一样受本文件约束。
    "api_keys",
    # 执行轨迹持久化：思考段 / 工具调用 / 错误行按 Run 落库，
    # 对话页的「任务耗时 · 概览 · 思考过程 · 命令输出」刷新与换设备后仍可回看。
    "run_trace_items",
    # 跨轮记忆：每轮结束平台生成的工作记忆卡，下一轮开工注入执行指令。
    "task_memory_cards",
    # 任务 ↔ 外部 Agent 会话绑定（opencode / codex 跨轮续聊）。
    "task_runtime_sessions",
    # R5：执行 Agent 的五个附加能力开关，按 Agent 独立存储。
    "agent_capabilities",
    # R6：自动化与运行历史（软删后历史保留）。
    "automations",
    "automation_runs",
    # R7：用户上传 / Agent 投递文件的只读索引。
    "file_library",
    # 助理（Supervisor）编排层：外部事实 → 无状态判断 → 工单 → 派活 → 报告。
    # 执行仍归 tasks / agent_runs，这里只保存编排状态；13 张表同属一个迁移
    # （e1b7c4a9d2f6），因此一并纳入契约。
    "supervisor_settings",
    "supervisor_sources",
    "supervisor_policies",
    "supervisor_triggers",
    "supervisor_threads",
    "supervisor_evals",
    "supervisor_mandates",
    "supervisor_tickets",
    "supervisor_subscriptions",
    "supervisor_assignments",
    "supervisor_reports",
    "supervisor_digests",
    "supervisor_outbox",
    # §11.2 之外的新增表：助理知识库（RAG）。documents 是切块来源（对话 / docs / 项目记忆），
    # chunks 是检索单元（正文 + 词法 + 可选向量）；两者随来源替换同事务刷新。
    "knowledge_documents",
    "knowledge_chunks",
    # 微信接入（OpenClaw / 微信 ClawBot 只做传输层）：微信私聊 ↔ Flux 助理对话的映射，
    # 兼作入站消息幂等（last_message_id）。消息本身仍落 task_messages。
    "wechat_sessions",
    # 内部多 bot 群聊（2026-11-04）：群 / 成员 / epoch / 消息四张表同属一个迁移
    # （f6b2c9d4a81e）。成员是已有的 bot 对话（tasks.id），群消息按群内 seq 单调递增。
    "chat_groups",
    "chat_group_members",
    "chat_group_epochs",
    "chat_group_messages",
    # 群聊成员状态（每个 bot 在每个群的 last_seen_seq / turns / 私聊摘要）与
    # 分层记忆（scope=group 本群 / scope=team 跨群），同属迁移 b7d1a9c4e320。
    "chat_group_member_states",
    "chat_group_memories",
    # 团队协同（Swarm）：设置 / Job / 消息板。成员子任务仍落 tasks。
    "team_settings",
    "team_jobs",
    "team_messages",
    # 按审阅记录提交：不可变审阅快照与幂等提交回执（G2 / G5）。
    "git_reviews",
    "git_commit_receipts",
    # 内置模型（实施单 §5.3）：轮次快照与待执行记录 + 逻辑请求与账务状态关联。
    "task_turns",
    "turn_inference_refs",
    # R1：Flux 到 Bot 的单任务只读授权。只存任务引用、稳定身份绑定和最小快照，
    # 不复制任务原文、项目路径或凭据；同属迁移 d09f4b7a2c61。
    "flux_bot_links",
}


def test_metadata_matches_spec_table_list() -> None:
    assert set(Base.metadata.tables) == SPEC_TABLES


def test_every_table_has_uuid_pk_and_timestamps() -> None:
    """§11.5：主键一律 UUID，每张表必须有 created_at / updated_at。"""
    for name, table in Base.metadata.tables.items():
        if name == "task_pending_messages":
            # Sequence doubles as the durable FIFO key (including SQLite rowid).
            assert list(table.primary_key.columns.keys()) == ["seq"]
            assert table.c.seq.type.python_type is int
            assert table.c.launch_key.unique and table.c.run_id.unique
            assert not table.c.task_id.nullable
            continue
        if name in {"context_run_inputs", "agent_runs", "context_steps", "context_blobs"}:
            assert tuple(table.primary_key.columns)
            continue
        assert "id" in table.c, f"{name} 缺少主键 id"
        assert table.c["id"].primary_key, f"{name}.id 不是主键"
        required = (
            ("created_at",) if name == "context_handoff_refs" else ("created_at", "updated_at")
        )
        for column in required:
            assert column in table.c, f"{name} 缺少 {column}"


def test_schema_can_be_created_on_sqlite(tmp_path) -> None:
    """DDL 必须真的能建出来，而不只是元数据里列着。"""
    engine = create_engine(f"sqlite+aiosqlite:///{tmp_path / 'schema.db'}")

    async def _create() -> set[str]:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with engine.connect() as conn:
            return set(await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_table_names()))

    try:
        created = asyncio.run(_create())
    finally:
        asyncio.run(engine.dispose())

    assert created >= SPEC_TABLES


def test_indexes_cover_spec_query_columns() -> None:
    """§11.4：project_id、task status、agent status、created_at 需要有索引。"""
    expectations = {
        "tasks": ["project_id", "status"],
        "agents": ["status", "role"],
        "virtual_changes": ["project_id", "status"],
        "projects": ["organization_id"],
    }
    for table_name, columns in expectations.items():
        table = Base.metadata.tables[table_name]
        for column in columns:
            assert table.c[column].index, f"{table_name}.{column} 应有索引"


def test_migrated_schema_matches_metadata(tmp_path) -> None:
    """把 Alembic 迁移跑出来的表结构与 Base.metadata 逐列对比。

    防止「模型加了列但忘了写迁移」这种本地测得过、线上炸掉的漂移：
    verify.sh 的迁移往返只验能不能跑，不验与模型是否一致。
    """
    db_path = tmp_path / "migrated.db"
    url = f"sqlite+aiosqlite:///{db_path}"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(BACKEND_ROOT / "alembic.ini"),
            "-x",
            f"db_url={url}",
            "upgrade",
            "head",
        ],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr

    connection = sqlite3.connect(db_path)
    try:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        for table_name, table in Base.metadata.tables.items():
            rows = connection.execute(f'PRAGMA table_info("{table_name}")').fetchall()
            migrated_columns = {row[1] for row in rows}
            assert rows, f"迁移后的库里缺少元数据表 {table_name}"
            metadata_columns = {column.name for column in table.columns}
            assert migrated_columns == metadata_columns, (
                f"{table_name} 列不一致："
                f"仅元数据有 {metadata_columns - migrated_columns}，"
                f"仅迁移有 {migrated_columns - metadata_columns}"
            )
    finally:
        connection.close()

    # Reopening an already migrated database must be a no-op and preserve data.
    with sqlite3.connect(db_path) as connection:
        version = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        connection.execute("CREATE TABLE startup_preservation_probe (value TEXT NOT NULL)")
        connection.execute("INSERT INTO startup_preservation_probe VALUES ('keep-me')")
    repeated = subprocess.run(
        result.args, cwd=BACKEND_ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    assert repeated.returncode == 0, repeated.stderr
    with sqlite3.connect(db_path) as connection:
        assert (
            connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == version
        )
        assert (
            connection.execute("SELECT value FROM startup_preservation_probe").fetchone()[0]
            == "keep-me"
        )


def test_sqlite_migration_failure_rolls_back_ddl_and_can_retry(tmp_path) -> None:
    db_path = tmp_path / "interrupted.db"
    with sqlite3.connect(db_path) as connection:
        connection.execute("CREATE TABLE preservation_probe (value TEXT)")
        connection.execute("INSERT INTO preservation_probe VALUES ('keep-me')")
    code = """
from sqlalchemy import event
from sqlalchemy.engine import Engine
from alembic import command
from alembic.config import Config
@event.listens_for(Engine, 'after_cursor_execute')
def interrupt(conn, cursor, statement, parameters, context, many):
    if statement.lstrip().startswith('CREATE TABLE agents'):
        raise RuntimeError('injected-migration-failure')
config = Config()
config.set_main_option('script_location', 'migrations')
command.upgrade(config, 'head')
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "FLUX_DATABASE_URL": f"sqlite+aiosqlite:///{db_path}"},
    )
    assert result.returncode != 0
    assert "injected-migration-failure" in result.stderr
    with sqlite3.connect(db_path) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
        assert "agent_execution_logs" not in tables
        assert "alembic_version" not in tables
        assert connection.execute("SELECT value FROM preservation_probe").fetchone()[0] == "keep-me"
    retry = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-x",
            f"db_url=sqlite+aiosqlite:///{db_path}",
            "upgrade",
            "head",
        ],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert retry.returncode == 0, retry.stderr
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_sqlite_upgrades_existing_revision_without_losing_business_data(tmp_path) -> None:
    db_path = tmp_path / "existing.db"
    command = [
        sys.executable,
        "-m",
        "alembic",
        "-x",
        f"db_url=sqlite+aiosqlite:///{db_path}",
        "upgrade",
    ]
    first = subprocess.run(
        [*command, "64ccaac06660"],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert first.returncode == 0, first.stderr
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO organizations (id, name) VALUES (?, ?)",
            ("00000000000000000000000000000001", "preserved-organization"),
        )
    upgraded = subprocess.run(
        [*command, "head"],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert upgraded.returncode == 0, upgraded.stderr
    with sqlite3.connect(db_path) as connection:
        assert (
            connection.execute("SELECT name FROM organizations").fetchone()[0]
            == "preserved-organization"
        )
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
