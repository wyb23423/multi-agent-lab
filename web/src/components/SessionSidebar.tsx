import { useState } from "react";
import { useStore } from "../store";
import { UserSwitcher } from "./UserSwitcher";

export function SessionSidebar() {
  const sessions = useStore((s) => s.sessions);
  const currentId = useStore((s) => s.currentSessionId);
  const selectSession = useStore((s) => s.selectSession);
  const newSession = useStore((s) => s.newSession);
  const deleteSession = useStore((s) => s.deleteSession);
  const renameSession = useStore((s) => s.renameSession);

  return (
    <aside className="w-64 shrink-0 border-r border-ink-200 bg-white flex flex-col">
      <UserSwitcher />
      <div className="p-3 border-b border-ink-200">
        <button
          onClick={newSession}
          className="w-full text-sm rounded-md bg-ink-900 text-white py-2 hover:opacity-90"
        >
          + 新建对话
        </button>
      </div>
      <div className="flex-1 overflow-y-auto">
        {sessions.length === 0 ? (
          <div className="p-4 text-xs text-ink-600">暂无会话</div>
        ) : (
          <ul>
            {sessions.map((s) => (
              <SessionItem
                key={s.id}
                id={s.id}
                title={s.title}
                active={s.id === currentId}
                onClick={() => selectSession(s.id)}
                onRename={(t) => renameSession(s.id, t)}
                onDelete={() => {
                  if (confirm("确定删除这个会话？此操作不可撤销。")) {
                    deleteSession(s.id);
                  }
                }}
              />
            ))}
          </ul>
        )}
      </div>
      <div className="p-3 border-t border-ink-200 text-xs text-ink-600">
        multi-agent-lab
      </div>
    </aside>
  );
}

type ItemProps = {
  id: string;
  title: string;
  active: boolean;
  onClick: () => void;
  onRename: (title: string) => void;
  onDelete: () => void;
};

function SessionItem({ id, title, active, onClick, onRename, onDelete }: ItemProps) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(title);

  return (
    <li
      className={
        "group flex items-center gap-1 px-3 py-2 text-sm cursor-pointer " +
        (active ? "bg-ink-100 text-ink-900" : "hover:bg-ink-50 text-ink-800")
      }
      onClick={onClick}
    >
      {editing ? (
        <input
          autoFocus
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              onRename(draft.trim() || title);
              setEditing(false);
            } else if (e.key === "Escape") {
              setEditing(false);
              setDraft(title);
            }
          }}
          onBlur={() => {
            onRename(draft.trim() || title);
            setEditing(false);
          }}
          className="flex-1 rounded border border-ink-200 px-1 text-sm"
          onClick={(e) => e.stopPropagation()}
        />
      ) : (
        <span className="flex-1 truncate">
          {title || "未命名会话"}
        </span>
      )}
      <div className="hidden group-hover:flex gap-1 text-xs">
        <button
          className="text-ink-600 hover:text-ink-900"
          onClick={(e) => {
            e.stopPropagation();
            setEditing(true);
            setDraft(title);
          }}
          title="重命名"
        >
          ✎
        </button>
        <button
          className="text-ink-600 hover:text-red-600"
          onClick={(e) => {
            e.stopPropagation();
            onDelete();
          }}
          title="删除"
        >
          ✕
        </button>
      </div>
      <span className="sr-only">{id}</span>
    </li>
  );
}
