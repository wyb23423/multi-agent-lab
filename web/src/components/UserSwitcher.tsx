import { useState } from "react";
import { useStore } from "../store";

/**
 * 简易用户切换器：放在侧边栏顶部。
 *
 * 不是真正的鉴权 —— 仅靠 user_id 字符串做多用户隔离：
 *   - 后端对所有 session 接口做归属校验
 *   - 前端用 localStorage 记住当前选择的 user_id
 */
export function UserSwitcher() {
  const userId = useStore((s) => s.userId);
  const users = useStore((s) => s.users);
  const switchUser = useStore((s) => s.switchUser);
  const addUser = useStore((s) => s.addUser);
  const removeUser = useStore((s) => s.removeUser);

  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState("");

  return (
    <div className="p-3 border-b border-ink-200 bg-ink-50">
      <div className="text-[11px] text-ink-600 mb-1">当前用户</div>
      {adding ? (
        <div className="flex gap-1">
          <input
            autoFocus
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="新用户 id"
            className="flex-1 min-w-0 text-sm rounded border border-ink-200 px-2 py-1"
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                const v = draft.trim();
                if (v) addUser(v);
                setAdding(false);
                setDraft("");
              } else if (e.key === "Escape") {
                setAdding(false);
                setDraft("");
              }
            }}
          />
          <button
            className="text-xs text-ink-600"
            onClick={() => {
              setAdding(false);
              setDraft("");
            }}
            title="取消"
          >
            ✕
          </button>
        </div>
      ) : (
        <div className="flex gap-1 items-center">
          <select
            className="flex-1 min-w-0 text-sm rounded border border-ink-200 px-2 py-1 bg-white"
            value={userId}
            onChange={(e) => switchUser(e.target.value)}
          >
            {users.map((u) => (
              <option key={u} value={u}>
                {u}
              </option>
            ))}
          </select>
          <button
            className="text-ink-600 hover:text-ink-900 text-sm px-1"
            title="新增用户"
            onClick={() => setAdding(true)}
          >
            +
          </button>
          {users.length > 1 ? (
            <button
              className="text-ink-600 hover:text-red-600 text-sm px-1"
              title="从本地列表移除（不会删除服务端数据）"
              onClick={() => {
                if (confirm(`把用户 "${userId}" 从本地列表移除？`)) {
                  removeUser(userId);
                }
              }}
            >
              ✕
            </button>
          ) : null}
        </div>
      )}
    </div>
  );
}
