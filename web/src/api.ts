/**
 * 封装对 multi-agent-lab 后端的 HTTP 调用。
 * SSE 流式调用有单独的 streamChat 函数，带 AbortController。
 *
 * 多用户：所有涉及 session 的接口都要带 user_id，后端会做归属校验；
 * user_id 不匹配时后端返回 403，我们在错误里原样抛出，由 store 层处理。
 */
import type { AnyMessage, SessionInfo } from "./types";

const BASE = ""; // Vite 代理到 FastAPI

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(BASE + path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!resp.ok) {
    const text = await resp.text().catch(() => "");
    throw new Error(`${resp.status} ${resp.statusText}: ${text}`);
  }
  return resp.json() as Promise<T>;
}

function qs(params: Record<string, string | number | undefined>): string {
  const pairs: string[] = [];
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined) continue;
    pairs.push(`${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  }
  return pairs.length ? `?${pairs.join("&")}` : "";
}

// ---------- sessions ----------

export async function listSessions(userId: string): Promise<SessionInfo[]> {
  const data = await request<{ sessions: SessionInfo[] }>(
    `/api/sessions${qs({ user_id: userId })}`,
  );
  return data.sessions;
}

export async function createSession(
  userId: string,
  title = "",
): Promise<SessionInfo> {
  return request<SessionInfo>("/api/sessions", {
    method: "POST",
    body: JSON.stringify({ user_id: userId, title }),
  });
}

export async function renameSession(
  sessionId: string,
  userId: string,
  title: string,
): Promise<SessionInfo> {
  return request<SessionInfo>(
    `/api/sessions/${sessionId}${qs({ user_id: userId })}`,
    {
      method: "PATCH",
      body: JSON.stringify({ title }),
    },
  );
}

export async function deleteSession(
  sessionId: string,
  userId: string,
): Promise<void> {
  await request<{ ok: boolean }>(
    `/api/sessions/${sessionId}${qs({ user_id: userId })}`,
    { method: "DELETE" },
  );
}

export async function loadHistory(
  sessionId: string,
  userId: string,
): Promise<AnyMessage[]> {
  const data = await request<{ session_id: string; messages: AnyMessage[] }>(
    `/api/sessions/${sessionId}/history${qs({ user_id: userId })}`,
  );
  return data.messages;
}

/** 物理删除 session 下 id >= afterId 的全部消息。用于"编辑重发"。 */
export async function truncateAfter(
  sessionId: string,
  userId: string,
  afterId: number,
): Promise<number> {
  const data = await request<{ deleted: number }>(
    `/api/sessions/${sessionId}/messages${qs({
      user_id: userId,
      after_id: afterId,
    })}`,
    { method: "DELETE" },
  );
  return data.deleted;
}

// ---------- chat stream ----------

export type StreamHandlers = {
  /**
   * LLM 逐字增量。
   * 后端实际推送的是 JSON：{"text": "...", "agent": "writer" | ...}，
   * 这里在 parseAndDispatch 里解析后传给调用方；agent 字段可选，
   * 主要给前端用于区分"哪个 Agent 在说话"。
   */
  onToken?: (text: string, meta?: { agent?: string }) => void;
  onMessage?: (msg: AnyMessage) => void;
  onDone?: (final: Record<string, unknown>) => void;
  onError?: (err: string) => void;
};

/**
 * 以 SSE 方式发起 /api/chat/stream。
 * 返回 AbortController，外部保留它就能随时"停止对话"。
 *
 * 为什么不用 EventSource：EventSource 只支持 GET，无法传请求体；
 * 这里用 fetch + ReadableStream 手动解析 SSE。
 */
export function streamChat(
  params: { user_id: string; session_id: string; query: string },
  handlers: StreamHandlers,
): AbortController {
  const ctrl = new AbortController();

  (async () => {
    try {
      const resp = await fetch("/api/chat/stream", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "text/event-stream",
        },
        body: JSON.stringify(params),
        signal: ctrl.signal,
      });
      if (!resp.ok || !resp.body) {
        handlers.onError?.(`HTTP ${resp.status}`);
        return;
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        // SSE 事件之间用"空行"分隔，按 WHATWG spec 行终止符可能是
        // \r\n / \n / \r，于是事件分隔可能是 \r\n\r\n / \n\n / \r\r。
        // sse-starlette 默认吐 \r\n；早期我们按 \n\n 切，在 Windows 下
        // 永远切不出事件，UI 就一直卡在"…思考中"。这里用正则一次性覆盖。
        const frames = extractFrames(buffer);
        buffer = frames.rest;
        for (const raw of frames.events) {
          parseAndDispatch(raw, handlers);
        }
      }
    } catch (e) {
      if ((e as Error).name === "AbortError") {
        // 用户主动停止，不算错误
        return;
      }
      handlers.onError?.(String(e));
    }
  })();

  return ctrl;
}

/**
 * 从 buffer 里切出所有完整事件帧；不完整的尾部作为 rest 返回，
 * 下一次 reader.read() 会继续往后拼。
 *
 * 事件之间的分隔符按 SSE 规范可以是以下三种空行：
 *   \r\n\r\n（Windows / sse-starlette 默认）
 *   \n\n   （Unix 风格）
 *   \r\r   （极少见）
 */
function extractFrames(buffer: string): { events: string[]; rest: string } {
  const events: string[] = [];
  const SEP_RE = /\r\n\r\n|\n\n|\r\r/;
  let rest = buffer;
  while (true) {
    const m = SEP_RE.exec(rest);
    if (!m) break;
    events.push(rest.slice(0, m.index));
    rest = rest.slice(m.index + m[0].length);
  }
  return { events, rest };
}

function parseAndDispatch(frame: string, handlers: StreamHandlers): void {
  let event = "message";
  const dataLines: string[] = [];
  // 单行分隔也要兼容 \r\n / \n / \r，切完再做统一处理
  for (const rawLine of frame.split(/\r\n|\n|\r/)) {
    const line = rawLine;
    if (!line) continue;
    if (line.startsWith(":")) continue; // SSE 注释/心跳
    if (line.startsWith("event:")) {
      event = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      // SSE 规范：value 前如果有一个空格要剥掉；多空格/其它不剥
      const v = line.slice(5);
      dataLines.push(v.startsWith(" ") ? v.slice(1) : v);
    }
  }
  const data = dataLines.join("\n");
  if (!data) return;

  switch (event) {
    case "token": {
      // 后端约定：token 事件的 data 是 JSON，形如 {"text": "...", "agent": "..."}
      // 兼容：若后端改回纯字符串，也能直接透传（JSON.parse 失败时走 fallback）
      let text = data;
      let agent: string | undefined;
      try {
        const parsed = JSON.parse(data) as { text?: string; agent?: string };
        if (parsed && typeof parsed === "object" && typeof parsed.text === "string") {
          text = parsed.text;
          agent = parsed.agent;
        }
      } catch {
        // data 不是合法 JSON：按纯文本处理
      }
      handlers.onToken?.(text, { agent });
      break;
    }
    case "message": {
      try {
        handlers.onMessage?.(JSON.parse(data) as AnyMessage);
      } catch {
        // ignore
      }
      break;
    }
    case "done": {
      try {
        handlers.onDone?.(JSON.parse(data));
      } catch {
        handlers.onDone?.({});
      }
      break;
    }
    case "error":
      handlers.onError?.(data);
      break;
  }
}
