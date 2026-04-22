# multi-agent-lab

真正的多 Agent 系统骨架：每个 Agent 是一个**黑盒能力包**，拥有自己的
子图、工具、skill、prompt；上层（Supervisor、主图）与兄弟 Agent 完全感知不到
其内部实现。配套长期记忆（抗 token 溢出）+ RAG + MCP 工具网关 + SSE 流式输出。

技术栈：**Python 3.10+ / FastAPI / LangGraph / Chroma / SQLite / MCP SDK**

---

## 核心设计

### Agent 封装（面向对象 + LangGraph 子图）

```
           ┌──────────────────────────────┐
           │      BaseAgent（基类）        │
           │  ─────────────────────────    │
           │  • name / description         │
           │  • _build_subgraph() 子图工厂 │
           │  • run(main_state) 主入口     │
           │     ├ build_context(三层记忆) │
           │     └ subgraph.ainvoke(...)   │
           └──────────────────────────────┘
                        ▲
     ┌──────────────┬───┴────┬────────────┐
     │              │        │            │
  Researcher     Writer   Executor      Chat
 ┌─────────┐   ┌─────────┐ ┌─────────┐  ┌─────────┐
 │ tools/   │   │ tools/   │ │ tools/   │  │ tools/   │
 │ prompts/ │   │ skills/  │ │ prompts/ │  │ prompts/ │
 └─────────┘   │ prompts/ │ └─────────┘  └─────────┘
               └─────────┘
  工具：           工具：              工具：         工具：
  rag_search       list_skill_files    所有 MCP      （无）
  memory_search    read_skill_file
                   rag_search
                   memory_search
```

**关键特性**：

- 每个 Agent 是一个**独立子图**（ReAct 模式：`think` → 有 tool_calls 就 `act` → 回到 `think`）
- 每个 Agent 的工具 schema、skill 库、prompt 都**定义在自己包内**，无法跨 Agent 共享/窥视
- 主图只做**调度**：`Supervisor → 选一个 Agent 节点 → 回 Supervisor → ... → finalize → END`
- 加新 Agent = 新建一个子包 + 在 `registry.py` 里 `register(MyAgent())`

### 其他能力

- **三层长期记忆**：工作记忆（最近 N 轮原文）+ 滚动摘要（增量 LLM 压缩）+ 语义记忆（事实抽取 + 向量检索）；每个 Agent 子图进入前由 `build_context` 自动注入
- **抗 token 溢出**：`ContextBuilder` 按 `max_prompt_tokens` 预算从旧到新逐步裁剪
- **MCP 工具网关**：统一接入 stdio MCP server，`list_openai_tools(servers=, include=, exclude=)` 支持按需过滤
- **混合 RAG**：向量 + BM25 RRF 融合
- **SSE 流式**：按 checkpoint_ns 识别当前 token 归属哪个 Agent，过滤框架节点（Supervisor / finalize）

---

## 快速开始

### 后端

```bash
python -m venv .venv
.venv\Scripts\activate         # Windows
pip install -e ".[dev]"

cp .env.example .env            # 填 LLM_API_KEY / LLM_BASE_URL 等

uvicorn src.app.main:app --reload --port 8000
```

### 前端（`web/` 子目录，可选）

```bash
cd web
pnpm install
pnpm dev                        # 默认 http://localhost:5173
```

前端特性：多会话、SSE 流式、工具调用可视化、Agent 状态可视化、
停止对话（断开 SSE）、编辑历史 user 消息重新对话。Vite 已配置 `/api` 代理到
`http://127.0.0.1:8000`，因此只要后端运行即可。

接口：

```bash
# 对话
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"user_id":"u1","session_id":"s1","query":"你好"}'

# 流式（SSE）
curl -N -X POST http://localhost:8000/api/chat/stream \
  -H "Content-Type: application/json" \
  -d '{"user_id":"u1","session_id":"s1","query":"帮我写一篇小红书"}'

# 文档入库
curl -X POST http://localhost:8000/api/rag/ingest \
  -H "Content-Type: application/json" \
  -d '{"source":"brand.md","text":"..."}'

# 会话历史
curl http://localhost:8000/api/sessions/s1/history

# 可用 Agent 清单（不暴露 Agent 内部的工具/skill）
curl http://localhost:8000/api/agents

# 会话管理
curl "http://localhost:8000/api/sessions?user_id=u1"
curl -X POST http://localhost:8000/api/sessions \
     -H "Content-Type: application/json" \
     -d '{"user_id":"u1","title":""}'
curl -X DELETE http://localhost:8000/api/sessions/<sid>

# 编辑重发：把从某条消息(含)起的所有消息删掉，然后再用新内容 /api/chat/stream
curl -X DELETE "http://localhost:8000/api/sessions/<sid>/messages?after_id=42"
```

---

## 目录结构

```
multi-agent-lab/
├── src/
│   ├── app/                   FastAPI + SSE + Orchestrator
│   ├── agents/
│   │   ├── base.py            BaseAgent + build_react_subgraph 工厂
│   │   ├── registry.py        AgentRegistry（动态注册）
│   │   ├── graph.py           主图（动态绑定所有 Agent）
│   │   ├── state.py
│   │   ├── supervisor/        ← 调度者也是一个 Agent 包
│   │   │   ├── agent.py       决策节点函数
│   │   │   └── prompts/main.md
│   │   ├── researcher/        ← 黑盒 Agent
│   │   │   ├── agent.py
│   │   │   ├── tools.py       私有工具 schema + dispatch
│   │   │   └── prompts/main.md
│   │   ├── writer/
│   │   │   ├── agent.py
│   │   │   ├── tools.py       私有工具（list_skill_files / read_skill_file / rag_search / memory_search）
│   │   │   ├── prompts/main.md
│   │   │   └── skills/        ← 私有 skill 库（目录结构自由）
│   │   │       └── example-writer/
│   │   │           ├── SKILL.md            主指令（必有）
│   │   │           ├── _meta.json          元数据（必有）
│   │   │           ├── references/*.md     参考资料（可选）
│   │   │           ├── templates/*.md      模板（可选）
│   │   │           ├── assets/*.json       数据资产（可选）
│   │   │           └── scripts/*.py        脚本（可选）
│   │   ├── executor/
│   │   │   ├── agent.py
│   │   │   ├── tools.py       拉 MCP 工具
│   │   │   └── prompts/main.md
│   │   └── chat/
│   │       ├── agent.py
│   │       └── prompts/main.md
│   ├── core/
│   │   ├── llm.py             ChatOpenAI / Embeddings
│   │   ├── tokenizer.py       tiktoken
│   │   ├── db.py              SQLAlchemy schema
│   │   ├── logger.py
│   │   └── tool_impls.py      工具底层纯函数（rag_search_impl 等）
│   ├── memory/
│   │   ├── working.py
│   │   ├── summary.py
│   │   ├── semantic.py
│   │   └── context_builder.py
│   ├── rag/
│   │   ├── splitter.py
│   │   ├── retriever.py       VectorStore + HybridRetriever
│   │   └── indexer.py
│   ├── mcp_gateway/gateway.py
│   ├── skills/loader.py       SkillRegistry（按相对路径读文件，结构完全自由）
│   └── config/settings.py
├── tests/
├── .env.example
├── pyproject.toml
└── README.md
```

---

## 新增一个 Agent 的步骤

以"`CriticAgent`（质量校验）"为例：

```bash
mkdir -p src/agents/critic/prompts
touch src/agents/critic/__init__.py
```

1. 写 `src/agents/critic/prompts/main.md`（Agent 的身份指令）
2. 写 `src/agents/critic/tools.py`（`TOOL_SCHEMAS` + `dispatch`，或直接空列表）
3. 写 `src/agents/critic/agent.py`：

   ```python
   from pathlib import Path
   from src.agents.base import BaseAgent, build_react_subgraph
   from src.agents.critic.tools import TOOL_SCHEMAS, dispatch

   _PROMPT = (Path(__file__).parent / "prompts" / "main.md").read_text("utf-8")

   class CriticAgent(BaseAgent):
       name = "critic"
       description = "对已有草稿做幻觉检测与风格一致性校验..."

       def __init__(self):
           self._prompt = _PROMPT
           super().__init__()

       def _build_subgraph(self):
           return build_react_subgraph(
               system_prompt=self._prompt,
               tool_schemas=TOOL_SCHEMAS,
               dispatch=dispatch,
               max_steps=4,
           )
   ```

4. 在 `src/agents/registry.py` 的 `_bootstrap` 加一行：
   ```python
   reg.register(CriticAgent())
   ```

**就这些**。Supervisor 下次决策时自动感知到 critic 的存在，主图自动为它 add_node，上层无需任何改动。

---

## 运行时流程速查

### 简单闲聊
```
Supervisor → chat → Supervisor → finalize → END
```

### 写一篇带品牌口径的小红书
```
Supervisor → researcher（先查品牌资料）
          → Supervisor → writer（内部按需 read_skill_file('xxx','SKILL.md')
                                  → list_skill_files('xxx','templates')
                                  → read_skill_file('xxx','templates/intro.md')
                                  → rag_search 补素材 → 成稿）
          → Supervisor → finalize → END
```

### 读个文件并总结
```
Supervisor → executor（内部多步：list_dir → read_file → 总结）
          → Supervisor → finalize → END
```

每个 Agent 内部都有自己的 ReAct 循环，对外只暴露最终 answer。

---

## 已知限制 / 后续可迭代点

- **Supervisor 选 Agent 错了怎么办**：目前只靠 prompt 约束。可加 few-shot 例子、或在 prompt 里写明"研究类问题必须先 researcher 再 writer"这种业务规则
- **Agent 内部最大步数**：写死在 `build_react_subgraph(max_steps=...)`，可按 Agent 调
- **MCP Gateway 工具 schema 是快照**：Executor 启动时读一次，运行中 MCP server 新增工具需要重启
- **LangGraph checkpointer 是 MemorySaver**：进程重启即丢；生产请换 SqliteSaver
- **MCP SDK API 快速演进**：当前基于 `mcp>=1.1.0`，不兼容时参考 `mcp_gateway/gateway.py` 注释微调
- **非 OpenAI 家族 tokenizer**：用 `cl100k_base` 近似估算，裁剪安全但不精确
