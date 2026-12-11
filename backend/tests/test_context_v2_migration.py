"""Exercise the real Alembic upgrade against local copies with mixed old context."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection

_REVISIONS = ("b2d4f6a8c0e1", "d7e16ca04b32", "a4f7c2096e31")
_CONTEXT_HEAD = "a7c4e9b2d1f6"
_MERGE = _REVISIONS[-1]


@pytest.fixture
def migration_database(tmp_path: Path) -> Generator[tuple[Config, sa.Engine]]:
    database = tmp_path / "copied-flux.sqlite3"
    config = Config(cmd_opts=SimpleNamespace(x=[f"db_url=sqlite+aiosqlite:///{database}"]))
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "migrations"))
    engine = sa.create_engine(f"sqlite:///{database}")
    try:
        yield config, engine
    finally:
        engine.dispose()


def _seed_before_upgrade(connection: Connection) -> None:
    metadata = sa.MetaData()
    metadata.reflect(connection)
    tables = metadata.tables

    def new_id() -> str | UUID:
        value = uuid4()
        return value.hex if connection.dialect.name == "sqlite" else value

    task, project, group = new_id(), new_id(), new_id()
    connection.execute(tables["projects"].insert().values(id=project, name="release", metadata={}))
    connection.execute(
        tables["tasks"]
        .insert()
        .values(
            id=task,
            project_id=project,
            description="existing task",
            status="failed",
            confirmation={"actor": "user", "items": [{"label": "验收", "value": "保留原格式"}]},
        )
    )
    connection.execute(
        tables["chat_groups"].insert().values(id=group, project_id=project, name="existing group")
    )
    messages = tables["task_messages"]
    records = (
        ("user", "text", "user original", None),
        ("assistant", "run_finished", "runtime evidence", None),
        ("assistant", "summary", "old summary", {"from_task_id": None}),
        ("assistant", "handoff", "old handoff", {"run_id": "old-run"}),
        ("assistant", "handoff", "versioned handoff event", {"schema_version": 2}),
        ("user", "summary", "user original, unexpected kind", None),
    )
    for sequence, (role, kind, content, payload) in enumerate(records, 1):
        connection.execute(
            messages.insert().values(
                id=new_id(),
                task_id=task,
                seq=sequence,
                role=role,
                kind=kind,
                content=content,
                payload=payload,
            )
        )
    connection.execute(
        tables["agent_runs"].insert().values(id="old-run", status="failed", task_id=task)
    )
    task_key = f"task:{UUID(str(task))}"
    for number, (owner, seq, tool, blob) in enumerate(
        (
            (task_key, 3, "assistant_message", "a" * 64),
            ("old-run", 4, "assistant_message", "b" * 64),
            ("old-run", 5, "assistant_message", "c" * 64),
            ("old-run", 4, "workspace.read", "b" * 64),
            ("unrelated-run", 4, "assistant_message", "d" * 64),
        ),
        1,
    ):
        connection.execute(
            tables["context_steps"]
            .insert()
            .values(
                id=number,
                run_id=owner,
                kind="model_call",
                status="ok",
                target_ref=f"message:{seq}",
                tool=tool,
                result_sha256=blob,
            )
        )
        connection.execute(
            tables["context_step_tokens"]
            .insert()
            .values(
                id=new_id(),
                step_id=number,
                kind="keyword",
                token="source",
            )
        )
    for marker in "abcd":
        connection.execute(
            tables["context_blobs"]
            .insert()
            .values(
                id=new_id(),
                sha256=marker * 64,
                codec="raw",
                size_raw=1,
                size_stored=1,
                data=marker.encode("ascii"),
            )
        )
    state = tables["chat_group_member_states"]
    connection.execute(state.insert().values(id=new_id(), group_id=group, task_id=task))
    group_memory = tables["chat_group_memories"]
    connection.execute(
        group_memory.insert().values(id=new_id(), group_id=group, content="old group")
    )
    connection.execute(group_memory.insert().values(id=new_id(), scope="team", content="old team"))
    connection.execute(
        tables["chat_group_messages"]
        .insert()
        .values(
            id=new_id(),
            group_id=group,
            role="user",
            seq=1,
            content="original group message",
        )
    )
    connection.execute(
        tables["task_memory_cards"]
        .insert()
        .values(
            id=new_id(),
            task_id=task,
            run_id="old-run",
            content="old task card",
        )
    )
    connection.execute(
        tables["task_runtime_sessions"]
        .insert()
        .values(
            id=new_id(),
            task_id=task,
            runtime_id="codex",
            session_id="old-thread",
        )
    )
    notes = tables["project_memory"]
    for content, source in (
        ("derived run note", {"source": "task_settle", "task_id": str(task), "run_id": "old-run"}),
        ("keep unknown", {}),
        ("keep incomplete source", {"source": "task_settle"}),
    ):
        connection.execute(
            notes.insert().values(
                id=new_id(),
                project_id=project,
                type="agent_notes",
                content=content,
                metadata=source,
            )
        )
    change = tables["virtual_changes"]
    values = dict(
        id=new_id(),
        task_id=task,
        project_id=project,
        file_path="test.txt",
        original_content="before",
        proposed_content="after",
        status="failed",
    )
    if "verification" in change.c:
        values["verification"] = {
            "status": "failed",
            "output": "assert failed",
            "rollback": "restored",
        }
    connection.execute(change.insert().values(**values))


def _verify_after_upgrade(connection: Connection, *, has_verification: bool) -> None:
    contents = (
        connection.execute(sa.text("SELECT content FROM task_messages ORDER BY seq"))
        .scalars()
        .all()
    )
    assert contents == [
        "user original",
        "runtime evidence",
        "old summary",
        "old handoff",
        "versioned handoff event",
        "user original, unexpected kind",
    ]
    contents = (
        connection.execute(sa.text("SELECT content FROM project_memory ORDER BY content"))
        .scalars()
        .all()
    )
    assert contents == ["derived run note", "keep incomplete source", "keep unknown"]
    metadata = sa.MetaData()
    metadata.reflect(connection)
    for table, count in {
        "task_memory_cards": 1,
        "chat_group_member_states": 1,
        "chat_group_memories": 2,
        "task_runtime_sessions": 1,
    }.items():
        assert (
            connection.scalar(sa.select(sa.func.count()).select_from(metadata.tables[table]))
            == count
        )
    tasks = metadata.tables["tasks"]
    confirmation = connection.scalar(sa.select(tasks.c.confirmation))
    assert confirmation["items"][0]["value"] == "保留原格式"
    assert (
        connection.scalar(sa.text("SELECT content FROM chat_group_messages"))
        == "original group message"
    )
    assert connection.scalar(sa.text("SELECT original_content FROM virtual_changes")) == "before"
    if has_verification:
        change = metadata.tables["virtual_changes"]
        assert connection.scalar(sa.select(change.c.verification))["rollback"] == "restored"
    assert connection.execute(
        sa.text("SELECT id FROM context_steps ORDER BY id")
    ).scalars().all() == [1, 2, 3, 4, 5]
    assert connection.execute(
        sa.text("SELECT step_id FROM context_step_tokens ORDER BY step_id")
    ).scalars().all() == [1, 2, 3, 4, 5]
    assert connection.execute(
        sa.text("SELECT sha256 FROM context_blobs ORDER BY sha256")
    ).scalars().all() == [marker * 64 for marker in "abcd"]
    assert "context_source_id" in tasks.c
    for table in ("context_handoff_refs", "context_run_inputs"):
        assert table in metadata.tables


@pytest.mark.parametrize("starting_revision", _REVISIONS)
def test_context_upgrade_preserves_existing_rows_from_either_head(
    migration_database: tuple[Config, sa.Engine], starting_revision: str
) -> None:
    config, engine = migration_database
    command.upgrade(config, starting_revision)
    with engine.begin() as connection:
        has_verification = "verification" in {
            column["name"] for column in sa.inspect(connection).get_columns("virtual_changes")
        }
        _seed_before_upgrade(connection)
    head = ScriptDirectory.from_config(config).get_current_head()
    assert head is not None
    for revision in (_CONTEXT_HEAD, head):
        command.upgrade(config, revision)
        with engine.connect() as connection:
            assert connection.scalars(sa.text("SELECT version_num FROM alembic_version")).all() == [
                revision
            ]
            _verify_after_upgrade(connection, has_verification=has_verification)
    command.downgrade(config, _MERGE)
    command.upgrade(config, head)
    with engine.connect() as connection:
        assert connection.scalars(sa.text("SELECT version_num FROM alembic_version")).all() == [
            head
        ]
        _verify_after_upgrade(connection, has_verification=has_verification)
