import { useState } from "react";
import { useStore } from "../store";

export function ChatInput() {
  const sendQuery = useStore((s) => s.sendQuery);
  const stop = useStore((s) => s.stop);
  const isStreaming = useStore((s) => s.isStreaming);
  const [text, setText] = useState("");

  const submit = async () => {
    const q = text.trim();
    if (!q || isStreaming) return;
    setText("");
    await sendQuery(q);
  };

  return (
    <div className="border-t border-ink-200 bg-white p-3">
      <div className="mx-auto max-w-3xl flex gap-2 items-end">
        <textarea
          className="flex-1 resize-none rounded-md border border-ink-200 px-3 py-2 text-sm focus:outline-none focus:border-ink-600"
          rows={2}
          placeholder="和 multi-agent 对话…（Enter 发送，Shift+Enter 换行）"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submit();
            }
          }}
          disabled={isStreaming}
        />
        {isStreaming ? (
          <button
            onClick={stop}
            className="rounded-md bg-red-600 text-white text-sm px-4 py-2 hover:opacity-90"
          >
            停止
          </button>
        ) : (
          <button
            onClick={submit}
            disabled={!text.trim()}
            className="rounded-md bg-ink-900 text-white text-sm px-4 py-2 hover:opacity-90 disabled:opacity-50"
          >
            发送
          </button>
        )}
      </div>
    </div>
  );
}
