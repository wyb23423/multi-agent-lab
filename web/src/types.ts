/**
 * 与后端 src/core/db.py 中 messages.type 以及 src/memory/events.py
 * emit_* 的字段严格对应。
 *
 * 注：来自 /history 的消息有 created_at，来自 SSE event=message 的没有；
 * 为了一套组件统一渲染，created_at 统一为 optional。
 */

export type SessionInfo = {
  id: string;
  user_id: string;
  title: string;
  created_at: string | null;
  updated_at: string | null;
};

type Base = {
  id: number;
  created_at?: string | null;
};

/** messages.type = "text"，常规用户 / AI 文字消息。 */
export type TextMessage = Base & {
  type: "text";
  role: "user" | "assistant" | "system";
  content: string;
  meta: Record<string, unknown>;
};

/** messages.type = "action_execution"，LLM 发起的某次工具调用。 */
export type ActionExecutionMessage = Base & {
  type: "action_execution";
  role: "";
  content: "";
  meta: {
    agent: string;
    tool_call_id: string;
    name: string;
    args: Record<string, unknown>;
  };
};

/** messages.type = "result"，工具执行结果。 */
export type ResultMessage = Base & {
  type: "result";
  role: "";
  /** 工具返回字符串 */
  content: string;
  meta: {
    agent: string;
    tool_call_id: string;
    action_id: number;
    name: string;
  };
};

/** messages.type = "agent_state"，agent 的生命周期 / 路由事件。 */
export type AgentStateMessage = Base & {
  type: "agent_state";
  role: "";
  content: "";
  meta: {
    agent: string;
    phase: "routing" | "start" | "end" | string;
    reason?: string;
  };
};

export type AnyMessage =
  | TextMessage
  | ActionExecutionMessage
  | ResultMessage
  | AgentStateMessage;

/**
 * 客户端侧的临时气泡：LLM 正在吐字，还没落库。
 * stream 收到 event=token 时一路追加 content；
 * 收到 event=message 且 type=text&role=assistant 时，用后端返回的真实 id 取代它。
 */
export type StreamingTextMessage = {
  id: string; // 形如 "streaming-<uuid>"
  type: "streaming";
  role: "assistant";
  content: string;
};

export type DisplayMessage = AnyMessage | StreamingTextMessage;

export type SseEventName = "token" | "message" | "done" | "error";
