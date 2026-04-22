import { useMemo } from "react";
import type {
  ActionExecutionMessage,
  DisplayMessage,
  ResultMessage,
} from "../types";
import { AgentStateRow } from "./messages/AgentStateRow";
import { TextBubble } from "./messages/TextBubble";
import { ToolCallCard } from "./messages/ToolCallCard";

type ToolPair = {
  action: ActionExecutionMessage;
  result?: ResultMessage;
};

/**
 * 把 action_execution 和 result 按 tool_call_id 配对，组件里当作一条渲染。
 * 配对失败（例如流刚到 action 还没到 result）时，result 为 undefined，
 * UI 表现为"运行中"状态。
 */
function pairToolMessages(msgs: DisplayMessage[]): {
  items: Array<
    | { kind: "message"; msg: DisplayMessage }
    | { kind: "tool"; pair: ToolPair }
  >;
} {
  const items: Array<
    | { kind: "message"; msg: DisplayMessage }
    | { kind: "tool"; pair: ToolPair }
  > = [];
  const actionIndex = new Map<string, number>(); // tool_call_id -> items index

  for (const m of msgs) {
    if (m.type === "action_execution") {
      actionIndex.set(m.meta.tool_call_id, items.length);
      items.push({ kind: "tool", pair: { action: m } });
    } else if (m.type === "result") {
      const idx = actionIndex.get(m.meta.tool_call_id);
      if (idx !== undefined) {
        const cur = items[idx];
        if (cur.kind === "tool") {
          cur.pair = { ...cur.pair, result: m };
        }
      } else {
        // 落单的 result，兜底单独展示
        items.push({ kind: "message", msg: m });
      }
    } else {
      items.push({ kind: "message", msg: m });
    }
  }
  return { items };
}

export function MessageList({ messages }: { messages: DisplayMessage[] }) {
  const { items } = useMemo(() => pairToolMessages(messages), [messages]);

  return (
    <div className="mx-auto max-w-3xl flex flex-col gap-3">
      {items.map((item, i) => {
        if (item.kind === "tool") {
          return (
            <ToolCallCard
              key={`tool-${item.pair.action.meta.tool_call_id}-${i}`}
              action={item.pair.action}
              result={item.pair.result}
            />
          );
        }
        const m = item.msg;
        if (m.type === "text" || m.type === "streaming") {
          return <TextBubble key={`text-${m.id}`} msg={m} />;
        }
        if (m.type === "agent_state") {
          return <AgentStateRow key={`state-${m.id}`} msg={m} />;
        }
        // ResultMessage 落单（理论上上面 pair 时已处理）
        return null;
      })}
    </div>
  );
}
