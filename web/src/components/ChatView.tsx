import { useEffect, useRef } from "react";
import { ChatInput } from "./ChatInput";
import { MessageList } from "./MessageList";
import { useDisplayMessages, useStore } from "../store";

export function ChatView() {
  const sessionId = useStore((s) => s.currentSessionId);
  const messages = useDisplayMessages();
  const isStreaming = useStore((s) => s.isStreaming);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, isStreaming]);

  if (!sessionId) {
    return (
      <div className="flex-1 flex items-center justify-center text-ink-600 text-sm">
        点击左上角"新建对话"开始
      </div>
    );
  }

  return (
    <>
      <div className="flex-1 overflow-y-auto px-6 py-4">
        <MessageList messages={messages} />
        <div ref={bottomRef} />
      </div>
      <ChatInput />
    </>
  );
}
