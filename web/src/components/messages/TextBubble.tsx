import { useState } from "react";
import type { StreamingTextMessage, TextMessage } from "../../types";
import { useStore } from "../../store";

type Props = { msg: TextMessage | StreamingTextMessage };

/**
 * 用户 / AI 的文字气泡。
 *
 * 用户消息右侧提供"编辑"按钮：点击后进入编辑态，
 * 保存时调用 store.editAndResend，后端会截断该条（含）起的所有消息，
 * 然后以新内容发起新一轮对话。
 */
export function TextBubble({ msg }: Props) {
  const isUser = msg.role === "user";
  const isStreaming = msg.type === "streaming";
  const editAndResend = useStore((s) => s.editAndResend);
  const isBusy = useStore((s) => s.isStreaming);

  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(
    msg.type === "text" ? msg.content : "",
  );

  const bubbleCls = isUser
    ? "bg-ink-900 text-white"
    : "bg-white text-ink-900 border border-ink-200";

  if (editing && msg.type === "text") {
    return (
      <div className="flex justify-end">
        <div className="w-full max-w-[80%] rounded-lg border border-ink-200 bg-white p-2">
          <textarea
            autoFocus
            className="w-full min-h-[60px] outline-none text-sm"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
          <div className="flex justify-end gap-2 mt-1">
            <button
              className="text-xs text-ink-600 px-2 py-1"
              onClick={() => {
                setEditing(false);
                setDraft(msg.content);
              }}
            >
              取消
            </button>
            <button
              className="text-xs bg-ink-900 text-white rounded px-2 py-1 disabled:opacity-50"
              disabled={!draft.trim() || isBusy}
              onClick={async () => {
                const q = draft.trim();
                setEditing(false);
                // editAndResend 内部会截断 msg.id（含）之后的所有消息，
                // 然后用新内容发起新一轮对话
                await editAndResend(msg.id as number, q);
              }}
            >
              保存并重新发送
            </button>
          </div>
        </div>
      </div>
    );
  }

  // 将 group 提升到外层 flex 容器，按钮作为气泡的兄弟节点（而不是
  // 绝对定位到气泡外），这样鼠标从气泡移动到按钮时依然在 group 内部，
  // group-hover 不会中断，避免"移过去就消失"。
  return (
    <div
      className={
        "group flex items-start gap-1 " +
        (isUser ? "justify-end" : "justify-start")
      }
    >
      {/*
       * 只在消息已经落库（id > 0）时才显示编辑按钮。
       * sendQuery 里乐观插入的 user 消息 id 是 -Date.now()，后端 emit_text
       * 对 user-text 不会走 SSE 推回来，所以负数 id 在落库前不会被替换。
       * 此时允许编辑会导致 DELETE /messages?after_id=<负数> → 400。
       */}
      {isUser && msg.type === "text" && (msg.id as number) > 0 ? (
        <button
          className="self-center opacity-0 group-hover:opacity-100 transition-opacity text-ink-600 hover:text-ink-900 text-xs px-1"
          title="编辑并重新发送"
          onClick={() => {
            setDraft(msg.content);
            setEditing(true);
          }}
        >
          ✎
        </button>
      ) : null}
      <div
        className={
          "relative max-w-[80%] rounded-lg px-3 py-2 text-sm whitespace-pre-wrap " +
          bubbleCls
        }
      >
        {msg.content || (isStreaming ? "…" : "")}
        {isStreaming ? <BlinkingCaret /> : null}
      </div>
    </div>
  );
}

function BlinkingCaret() {
  return (
    <span className="ml-0.5 inline-block w-1.5 h-4 align-middle bg-current opacity-60 animate-pulse" />
  );
}
