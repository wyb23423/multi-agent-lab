import type { AgentStateMessage } from "../../types";

const PHASE_LABEL: Record<string, string> = {
  routing: "路由到",
  start: "进入",
  end: "完成",
};

/**
 * Agent 生命周期的极简横条：
 *   · supervisor 路由到 researcher
 *   · researcher 进入
 *   · researcher 完成
 */
export function AgentStateRow({ msg }: { msg: AgentStateMessage }) {
  const phase = msg.meta.phase;
  const label = PHASE_LABEL[phase] ?? phase;
  const agent = msg.meta.agent;
  const reason = msg.meta.reason;

  return (
    <div className="flex items-center gap-2 text-[11px] text-ink-600 my-1">
      <span className="flex-1 border-t border-dashed border-ink-200" />
      <span>
        {label} <span className="font-mono">{agent}</span>
        {reason ? <span className="ml-1 opacity-70">（{reason}）</span> : null}
      </span>
      <span className="flex-1 border-t border-dashed border-ink-200" />
    </div>
  );
}
