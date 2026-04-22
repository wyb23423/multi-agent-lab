import { useEffect } from "react";
import { SessionSidebar } from "./components/SessionSidebar";
import { ChatView } from "./components/ChatView";
import { useStore } from "./store";

export default function App() {
  const loadSessions = useStore((s) => s.loadSessions);
  const error = useStore((s) => s.error);

  useEffect(() => {
    loadSessions();
  }, [loadSessions]);

  return (
    <div className="flex h-full">
      <SessionSidebar />
      <main className="flex-1 flex flex-col min-w-0">
        {error ? (
          <div className="bg-red-50 border-b border-red-200 text-red-700 text-sm px-4 py-2">
            {error}
          </div>
        ) : null}
        <ChatView />
      </main>
    </div>
  );
}
