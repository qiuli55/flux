/**
 * 深度研究：用 mock 事件流驱动可复用的 Research run 并行任务树。
 * 数据层在 components/research/mockResearchRun.ts，接入真实并行任务事件时替换该 hook 即可。
 */
import {
  MOCK_RESEARCH,
  ResearchRun,
  useMockResearchRun,
} from "../components/research";
import { Badge, Button, PageHead } from "../shell/ui";

export function ResearchPage() {
  const run = useMockResearchRun();

  return (
    <div className="rr-page">
      <PageHead
        title="深度研究"
        desc="并行 agent 同时研究同一个问题，实时展开任务、步骤与结论。"
      >
        <Badge tone="blue">模拟数据</Badge>
        <Button icon="refresh" onClick={run.restart}>
          重播
        </Button>
      </PageHead>

      <div className="rr-stage">
        <ResearchRun
          key={run.runId}
          question={run.question}
          split={run.split}
          tasks={run.tasks}
          answer={run.answer}
          status={run.status}
          metrics={run.metrics}
          runningCount={run.runningCount}
          subtitle={`${MOCK_RESEARCH.tasks.length} agents in parallel`}
          onStop={run.stop}
          onRestart={run.restart}
        />
      </div>
    </div>
  );
}
