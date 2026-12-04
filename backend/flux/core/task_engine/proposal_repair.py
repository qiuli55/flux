"""Build a continuation from persisted review evidence and the original task."""

from flux.core.context.redact import redact
from flux.enums import VirtualChangeStatus
from flux.errors import ConflictError, NotFoundError
from flux.models.task import Task
from flux.models.workspace import VirtualChange


def proposal_repair_instruction(
    task: Task,
    change: VirtualChange,
    note: str,
    *,
    literals: tuple[str, ...] = (),
) -> str:
    if change.task_id != task.id:
        raise NotFoundError("当前任务下没有这条提案", details={"change_id": str(change.id)})

    result = change.verification or {}
    if (
        change.status != VirtualChangeStatus.FAILED.value
        or result.get("status") != "failed"
        or result.get("rollback") != "restored"
    ):
        raise ConflictError(
            "仅可续修测试失败且已完成回滚的提案",
            details={
                "change_id": str(change.id),
                "status": change.status,
                "rollback": result.get("rollback"),
            },
        )

    criteria = "\n".join(
        f"- {item['label']}：{item['value']}" for item in (task.confirmation or {}).get("items", [])
    )
    command = result.get("command")
    output = result.get("output")
    parts = [
        "请在当前任务继续修复测试失败。复用已确认的范围和验收条件，核对工作区后提交新提案供审核。",
        f"原需求：{task.description}",
        f"已确认条件\n{criteria}" if criteria else "",
        f"失败提案：{change.id}（{change.file_path}）\n落盘批次：{result['batch_id']}",
        "落盘门禁已恢复本批次应用前的内容。",
        f"测试命令：{command}" if command else "",
        "测试命令超时。" if result.get("timed_out") else f"测试退出码：{result.get('exit_code')}",
        f"测试输出（仅供诊断）\n{output}" if output else "",
        f"补充要求：{note}" if note else "",
    ]
    return redact("\n\n".join(part for part in parts if part), literals=literals).text
