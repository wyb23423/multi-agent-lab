import { useState } from "react";
import type {
  ActionExecutionMessage,
  ResultMessage,
} from "../../types";

type Props = {
  action: ActionExecutionMessage;
  result?: ResultMessage;
};

/**
 * 工具调用卡片：action + 可选的 result。
 * 折叠态只显示一行摘要，展开态显示完整参数 / 返回内容。
 */
export function ToolCallCard({ action, result }: Props) {
  const [open, setOpen] = useState(false);
  const { agent, name, args } = action.meta;
  const done = Boolean(result);

  return (
    <div className="flex justify-start">
      <div className="max-w-[90%] w-full rounded-lg border border-ink-200 bg-ink-50 text-xs">
        <button
          className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ink-100 rounded-lg"
          onClick={() => setOpen((v) => !v)}
        >
          <span
            className={
              "inline-block w-2 h-2 rounded-full " +
              (done ? "bg-emerald-500" : "bg-amber-400 animate-pulse")
            }
          />
          <span className="font-mono text-ink-800">{name}</span>
          <span className="text-ink-600">@{agent}</span>
          <span className="ml-auto text-ink-600">
            {done ? "已完成" : "运行中…"}
          </span>
          <span className="text-ink-600">{open ? "▴" : "▾"}</span>
        </button>
        {open ? (
          <div className="border-t border-ink-200 px-3 py-2 space-y-2">
            <div>
              <div className="text-ink-600 mb-1">参数</div>
              <pre className="bg-white rounded p-2 overflow-x-auto text-[11px] leading-relaxed">
                {JSON.stringify(args, null, 2)}
              </pre>
            </div>
            {result ? (
              <div>
                <div className="text-ink-600 mb-1">结果</div>
                <pre className="bg-white rounded p-2 overflow-x-auto text-[11px] leading-relaxed whitespace-pre-wrap">
                  {result.content}
                </pre>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
