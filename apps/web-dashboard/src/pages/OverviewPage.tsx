import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Task } from "../api/types";
import type { View } from "../app/router";
import { queueSoloIntent } from "../app/soloIntent";
import { queueIdeIntent } from "../app/commands";
import { Icon } from "../shell/Icon";
import {
  Badge,
  Button,
  Card,
  Empty,
  PageHead,
  SectionTitle,
  Stat,
} from "../shell/ui";

const STATUS: Record<
  Task["status"],
  { label: string; tone: "default" | "brand" | "green" | "orange" | "red" }
> = {
  pending: { label: "待处理", tone: "default" },
  running: { label: "执行中", tone: "brand" },
  waiting_for_user_decision: { label: "等待确认", tone: "orange" },
  completed: { label: "已完成", tone: "green" },
  failed: { label: "执行失败", tone: "red" },
  cancelled: { label: "已取消", tone: "default" },
};

export function OverviewPage({ navigate }: { navigate: (view: View) => void }) {
  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: api.listProjects,
  });
  const tasks = useQuery({
    queryKey: ["tasks", "overview"],
    queryFn: () => api.listTasks({ limit: 50 }),
    refetchInterval: 15_000,
  });
  const changes = useQuery({
    queryKey: ["changes", "pending"],
    queryFn: () => api.listChanges("pending"),
  });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.listAgents });
  const dsh = useQuery({ queryKey: ["dsh-status"], queryFn: api.dshStatus });
  const queries = [projects, tasks, changes, agents, dsh];
  const fetching = queries.some((query) => query.isFetching);
  const recent = [...(tasks.data ?? [])]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .slice(0, 6);
  const openTask = (id: string) => {
    queueSoloIntent(`open-task:${id}`);
    navigate("solo");
  };
  const newTask = () => {
    queueSoloIntent("new-task");
    navigate("solo");
  };
  const review = () => {
    queueIdeIntent("changes");
    navigate("ide");
  };
  const value = (
    query: { isPending: boolean; isError: boolean },
    count: number,
  ) => (query.isPending ? "…" : query.isError ? "—" : count);

  return (
    <>
      <PageHead
        title="工作概览"
        desc="继续手头的任务，检查等待确认的事项，或开始一次新的协作。"
      >
        <Button
          icon="refresh"
          busy={fetching}
          onClick={() => {
            queries.forEach((query) => void query.refetch());
          }}
        >
          刷新
        </Button>
        <Button variant="primary" icon="plus" onClick={newTask}>
          新建任务
        </Button>
      </PageHead>
      {queries.some((query) => query.isError) ? (
        <div className="fx-notice fx-error" role="alert">
          部分工作区数据暂时无法读取，请刷新重试。无法读取的指标显示为「—」。
        </div>
      ) : null}
      <div className="fx-stats flx-overview-stats">
        <Stat
          label="工作项目"
          value={value(projects, projects.data?.length ?? 0)}
          icon="folder"
        />
        <Stat
          label="正在执行"
          value={value(
            tasks,
            tasks.data?.filter((task) => task.status === "running").length ?? 0,
          )}
          icon="activity"
        />
        <Stat
          label="等待你的确认"
          value={value(
            tasks,
            tasks.data?.filter(
              (task) => task.status === "waiting_for_user_decision",
            ).length ?? 0,
          )}
          icon="bell"
        />
        <Stat
          label="待审查变更"
          value={value(changes, changes.data?.length ?? 0)}
          icon="diff"
        />
      </div>
      <div className="flx-overview-layout">
        <div className="fx-col fx-gap-4">
          <Card>
            <div className="flx-card-heading">
              <SectionTitle>最近任务</SectionTitle>
              <Button
                size="sm"
                variant="quiet"
                onClick={() => navigate("tasks")}
              >
                查看看板
                <Icon name="arrowright" />
              </Button>
            </div>
            {tasks.isPending ? (
              <Empty icon="clock" title="正在读取任务…" />
            ) : tasks.isError ? (
              <Empty title="任务暂时不可用" desc="请使用上方刷新按钮重试" />
            ) : recent.length === 0 ? (
              <Empty
                title="从第一个任务开始"
                desc="描述需求后，执行、确认与审查都会保留在任务中。"
              />
            ) : (
              recent.map((task) => (
                <button
                  key={task.id}
                  className="flx-recent-task"
                  onClick={() => openTask(task.id)}
                >
                  <span className="flx-task-symbol">
                    <Icon
                      name={task.status === "completed" ? "check" : "layers"}
                    />
                  </span>
                  <span className="fx-grow">
                    <strong>{task.description}</strong>
                    <small>
                      {projects.data?.find(
                        (project) => project.id === task.project_id,
                      )?.name ?? "工作区任务"}{" "}
                      · {new Date(task.created_at).toLocaleDateString()}
                    </small>
                  </span>
                  <Badge tone={STATUS[task.status].tone} dot>
                    {STATUS[task.status].label}
                  </Badge>
                  <Icon name="chevron" />
                </button>
              ))
            )}
          </Card>
          <Card>
            <div className="flx-card-heading">
              <SectionTitle>等待审查</SectionTitle>
              <Button size="sm" variant="quiet" onClick={review}>
                打开审查
                <Icon name="arrowright" />
              </Button>
            </div>
            {changes.isPending ? (
              <Empty icon="clock" title="正在读取变更…" />
            ) : changes.isError ? (
              <Empty title="变更暂时不可用" />
            ) : !changes.data?.length ? (
              <Empty
                icon="check"
                title="没有待审查的变更"
                desc="生成的变更会在这里汇总，审核后才写入文件。"
              />
            ) : (
              changes.data.slice(0, 6).map((change) => (
                <button
                  key={change.id}
                  className="flx-change-row"
                  onClick={review}
                >
                  <Icon name="files" />
                  <span className="fx-grow fx-ellipsis fx-mono">
                    {change.file_path}
                  </span>
                  <Badge>{change.kind}</Badge>
                  <span className="flx-diff-count">
                    <i>+{change.added_lines}</i>
                    <em>−{change.removed_lines}</em>
                  </span>
                </button>
              ))
            )}
          </Card>
        </div>
        <div className="fx-col fx-gap-4">
          <Card pad>
            <div className="flx-eyebrow">工作空间</div>
            <h2 className="flx-section-heading">把注意力留给重要的工作。</h2>
            <p className="flx-supporting">
              从需求澄清到代码审查，在同一个空间里推进。
            </p>
            <Button block variant="primary" icon="plus" onClick={newTask}>
              开始新任务
            </Button>
            <button className="flx-text-action" onClick={() => navigate("ide")}>
              <Icon name="code" />
              打开代码工作区
              <Icon name="arrowright" />
            </button>
          </Card>
          <Card pad>
            <div className="fx-between">
              <SectionTitle>项目</SectionTitle>
              <Button
                size="sm"
                variant="quiet"
                onClick={() => {
                  queueSoloIntent("projects");
                  navigate("solo");
                }}
              >
                管理
              </Button>
            </div>
            {projects.isPending ? (
              <p className="flx-supporting">读取中…</p>
            ) : !projects.data?.length ? (
              <p className="flx-supporting">
                {projects.isError ? "项目暂时无法读取" : "尚未创建项目"}
              </p>
            ) : (
              projects.data.slice(0, 4).map((project) => (
                <div className="flx-project-row" key={project.id}>
                  <Icon name="folder" />
                  <span className="fx-ellipsis">{project.name}</span>
                </div>
              ))
            )}
          </Card>
          <Card pad>
            <div className="fx-between">
              <SectionTitle>运行环境</SectionTitle>
              <button
                className="fx-iconbtn"
                aria-label="查看系统诊断"
                onClick={() => navigate("diagnostics")}
              >
                <Icon name="arrowright" />
              </button>
            </div>
            <p className="flx-supporting">
              {dsh.data
                ? `${dsh.data.provider} / ${dsh.data.model}`
                : dsh.isPending
                  ? "正在连接运行时…"
                  : "运行时暂时不可用"}
            </p>
            <div className="fx-row fx-wrap fx-gap-2">
              {agents.data?.map((agent) => (
                <Badge
                  key={agent.id}
                  dot
                  tone={agent.state === "RUNNING" ? "brand" : "default"}
                >
                  {agent.spec.name} · {agent.state}
                </Badge>
              ))}
            </div>
            {agents.data?.length === 0 ? (
              <span className="flx-supporting">没有注册的 Agent</span>
            ) : null}
            <button
              className="flx-text-action"
              onClick={() => navigate("skills")}
            >
              <Icon name="puzzle" />
              管理能力资源
              <Icon name="arrowright" />
            </button>
          </Card>
        </div>
      </div>
    </>
  );
}
