/**
 * 全局应用状态：用户 / 会话列表 / 当前会话 / 消息列表 / 流式状态。
 *
 * 多用户：
 *   - userId 由本地 localStorage 持久化；UI 顶部提供切换/新建入口
 *   - 切换 userId → 清空 sessions / messages，重新拉对应用户的 sessions
 *   - 所有 API 调用都带上当前 userId；后端会做归属校验
 */
import { create } from "zustand";
import * as api from "./api";
import type {
  AnyMessage,
  DisplayMessage,
  SessionInfo,
  StreamingTextMessage,
  TextMessage,
} from "./types";

const USERS_LS_KEY = "mal.users";
const CURRENT_USER_LS_KEY = "mal.current_user";

function loadUsers(): string[] {
  try {
    const raw = localStorage.getItem(USERS_LS_KEY);
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr) && arr.every((x) => typeof x === "string")) {
        return arr;
      }
    }
  } catch {
    /* ignore */
  }
  return ["local-dev"];
}

function saveUsers(users: string[]) {
  localStorage.setItem(USERS_LS_KEY, JSON.stringify(users));
}

function loadCurrentUser(fallback: string): string {
  return localStorage.getItem(CURRENT_USER_LS_KEY) || fallback;
}

function saveCurrentUser(u: string) {
  localStorage.setItem(CURRENT_USER_LS_KEY, u);
}

type State = {
  // 用户
  users: string[];
  userId: string;

  // 会话
  sessions: SessionInfo[];
  currentSessionId: string | null;

  /** 当前会话的历史消息（含结构化事件），不含正在流式的临时气泡 */
  messages: AnyMessage[];
  /** 正在流式输出的临时 AI 气泡；只有 1 个或 null */
  streaming: StreamingTextMessage | null;
  /** 有无进行中的流；用来禁用输入 / 显示"停止"按钮 */
  isStreaming: boolean;
  error: string | null;

  /** 内部：当前流的 AbortController */
  _ctrl: AbortController | null;
};

type Actions = {
  // 用户
  switchUser: (userId: string) => Promise<void>;
  addUser: (userId: string) => Promise<void>;
  removeUser: (userId: string) => void;

  // 会话
  loadSessions: () => Promise<void>;
  newSession: () => Promise<void>;
  selectSession: (id: string) => Promise<void>;
  deleteSession: (id: string) => Promise<void>;
  renameSession: (id: string, title: string) => Promise<void>;

  // 对话
  sendQuery: (query: string) => Promise<void>;
  stop: () => void;

  // 编辑重发：把 session 从 msgId（含）开始截断，并用 newQuery 重新发起
  editAndResend: (msgId: number, newQuery: string) => Promise<void>;
};

const initialUsers = loadUsers();
const initialUser = loadCurrentUser(initialUsers[0] || "local-dev");
if (!initialUsers.includes(initialUser)) initialUsers.push(initialUser);
saveUsers(initialUsers);
saveCurrentUser(initialUser);

export const useStore = create<State & Actions>((set, get) => ({
  users: initialUsers,
  userId: initialUser,
  sessions: [],
  currentSessionId: null,
  messages: [],
  streaming: null,
  isStreaming: false,
  error: null,
  _ctrl: null,

  // ---------- 用户 ----------

  async switchUser(userId) {
    if (!userId || userId === get().userId) return;
    get().stop();
    saveCurrentUser(userId);
    set({
      userId,
      sessions: [],
      currentSessionId: null,
      messages: [],
      streaming: null,
      error: null,
    });
    await get().loadSessions();
  },

  async addUser(userId) {
    const uid = userId.trim();
    if (!uid) return;
    const users = get().users.includes(uid)
      ? get().users
      : [...get().users, uid];
    saveUsers(users);
    set({ users });
    await get().switchUser(uid);
  },

  removeUser(userId) {
    const users = get().users.filter((u) => u !== userId);
    if (users.length === 0) users.push("local-dev");
    saveUsers(users);
    set({ users });
    if (get().userId === userId) {
      get().switchUser(users[0]);
    }
  },

  // ---------- 会话 ----------

  async loadSessions() {
    try {
      const sessions = await api.listSessions(get().userId);
      set({ sessions });
      if (!get().currentSessionId && sessions.length > 0) {
        await get().selectSession(sessions[0].id);
      }
    } catch (e) {
      set({ error: String(e) });
    }
  },

  async newSession() {
    try {
      const s = await api.createSession(get().userId);
      set((st) => ({
        sessions: [s, ...st.sessions],
        currentSessionId: s.id,
        messages: [],
        streaming: null,
        error: null,
      }));
    } catch (e) {
      set({ error: String(e) });
    }
  },

  async selectSession(id) {
    get().stop();
    set({
      currentSessionId: id,
      messages: [],
      streaming: null,
      error: null,
    });
    try {
      const msgs = await api.loadHistory(id, get().userId);
      set({ messages: msgs });
    } catch (e) {
      set({ error: String(e) });
    }
  },

  async deleteSession(id) {
    try {
      await api.deleteSession(id, get().userId);
      const remaining = get().sessions.filter((s) => s.id !== id);
      set({ sessions: remaining });
      if (get().currentSessionId === id) {
        set({ currentSessionId: null, messages: [], streaming: null });
        if (remaining[0]) {
          await get().selectSession(remaining[0].id);
        }
      }
    } catch (e) {
      set({ error: String(e) });
    }
  },

  async renameSession(id, title) {
    try {
      const s = await api.renameSession(id, get().userId, title);
      set((st) => ({
        sessions: st.sessions.map((x) => (x.id === id ? s : x)),
      }));
    } catch (e) {
      set({ error: String(e) });
    }
  },

  // ---------- 对话 ----------

  async sendQuery(query) {
    const { userId, currentSessionId } = get();
    if (!currentSessionId) {
      await get().newSession();
    }
    const sid = get().currentSessionId!;
    if (get().isStreaming) return; // 防重入

    // 乐观 UI：
    // 1) 立即把 user 消息插入列表，前端不等后端 SSE 回推
    //    （后端 emit_text 是在 astream_events 外调的，user-text 其实不会通过
    //     SSE message 事件推回来，必须本地先显示）
    // 2) 同时放一个空的 streaming 占位，让对话框立刻进入"AI 思考中"状态，
    //    哪怕第一个 token 还要等几秒才到
    const tempUserId = -Date.now();
    const optimisticUser: TextMessage = {
      id: tempUserId,
      type: "text",
      role: "user",
      content: query,
      meta: {},
    };
    const pendingStreaming: StreamingTextMessage = {
      id: "streaming-pending",
      type: "streaming",
      role: "assistant",
      content: "",
    };
    set((st) => ({
      messages: [...st.messages, optimisticUser],
      streaming: pendingStreaming,
      isStreaming: true,
      error: null,
    }));

    const ctrl = api.streamChat(
      { user_id: userId, session_id: sid, query },
      {
        onMessage: (msg) => {
          set((st) => {
            // user-text 回推（如果后端将来改成推送）：用真实 id 替换乐观条目
            if (msg.type === "text" && msg.role === "user") {
              const idx = st.messages.findIndex(
                (m) =>
                  m.type === "text" &&
                  m.role === "user" &&
                  (m.id === tempUserId || m.content === msg.content),
              );
              if (idx !== -1) {
                const next = [...st.messages];
                next[idx] = msg;
                return { messages: next };
              }
              return { messages: [...st.messages, msg] };
            }
            // assistant 的正式文本消息到达时，清掉临时流式气泡
            if (msg.type === "text" && msg.role === "assistant") {
              return {
                messages: [...st.messages, msg],
                streaming: null,
              };
            }
            return { messages: [...st.messages, msg] };
          });
        },
        onToken: (t) => {
          // 防御：如果 api 层未能解包而把 JSON 字符串透传进来，这里兜一下，
          // 避免 {"text":"...","agent":"..."} 被直接拼到气泡里。
          let delta = t;
          if (
            typeof delta === "string" &&
            delta.length > 0 &&
            delta.charCodeAt(0) === 123 /* '{' */
          ) {
            try {
              const p = JSON.parse(delta) as { text?: string };
              if (p && typeof p.text === "string") delta = p.text;
            } catch {
              // 不是 JSON，按原样当文本处理
            }
          }

          set((st) => {
            // 首个 token 到达时，把占位 streaming 升级成带真实 id 的 streaming
            const cur =
              st.streaming && st.streaming.id !== "streaming-pending"
                ? st.streaming
                : {
                    id:
                      "streaming-" +
                      Math.random().toString(36).slice(2, 8),
                    type: "streaming" as const,
                    role: "assistant" as const,
                    content: "",
                  };
            return { streaming: { ...cur, content: cur.content + delta } };
          });
        },
        onDone: () => {
          set({ isStreaming: false, _ctrl: null, streaming: null });
          get().loadSessions();
          // 流式结束后重新拉一次 history，把乐观插入的 user 消息
          // （tempUserId 是负数占位）替换成带真实 DB id 的版本，
          // 否则刚发出的消息点"编辑并重新发送"会因 after_id<=0 被后端 400。
          // 只在仍是当前 session 时回写，防止用户切走后覆盖错列表。
          api
            .loadHistory(sid, userId)
            .then((msgs) => {
              if (get().currentSessionId === sid) {
                set({ messages: msgs });
              }
            })
            .catch(() => {
              // 回拉失败不影响主流程，保持乐观状态即可
            });
        },
        onError: (err) => {
          // 出错时也要清掉占位 streaming，否则界面会一直显示"思考中"
          set({
            isStreaming: false,
            _ctrl: null,
            error: err,
            streaming: null,
          });
        },
      },
    );
    set({ _ctrl: ctrl });
  },

  stop() {
    const ctrl = get()._ctrl;
    if (ctrl) {
      ctrl.abort();
    }
    set({ isStreaming: false, _ctrl: null });
  },

  async editAndResend(msgId, newQuery) {
    const sid = get().currentSessionId;
    if (!sid) return;
    get().stop();
    try {
      await api.truncateAfter(sid, get().userId, msgId);
      const msgs = await api.loadHistory(sid, get().userId);
      set({ messages: msgs, streaming: null });
      await get().sendQuery(newQuery);
    } catch (e) {
      set({ error: String(e) });
    }
  },
}));

/**
 * 给 UI 用的派生 selector：把 messages + streaming 合成可渲染列表。
 */
export function useDisplayMessages(): DisplayMessage[] {
  const messages = useStore((s) => s.messages);
  const streaming = useStore((s) => s.streaming);
  return streaming ? [...messages, streaming] : messages;
}
