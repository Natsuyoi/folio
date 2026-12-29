# 架构与可复现验收

```mermaid
flowchart LR
    Browser --> Nginx
    Nginx --> Next.js
    Nginx --> FastAPI
    FastAPI --> JWT
    JWT --> Agent
    JWT --> Worker
    Worker --> Embeddings
    Worker --> SQLite
    Agent --> Retrieval
    Retrieval --> SQLite
    Agent --> Tools
    Tools --> SQLite
    Agent --> LLM
    LLM -->|SSE| FastAPI
```

- backend/app/showcase.py：临时空间、配额预留与回收。每个游客持有独立用户、库、文件和会话；示例先写 FTS5，单 worker 异步补向量。
- documents.py / rag.py：UTF-8 或文本 PDF，按页切分（640 字、100 字重叠），单文件最多 120 页、1200 块。后台任务从 pending 到 processing，再到 ready 或 failed。重建时保留旧索引直至新结果提交。
- hybrid.py：按用户和库过滤候选；中文相邻双字、英文单词 BM25 与余弦通道各自排序。RRF = Σ 1/(60+rank)。混合模式取最多 3K（上限 30）候选，以 60×RRF + 0.5×查询词覆盖率 + 0.25×余弦分重排；忽略大小写与空白去重。不是神经网络交叉编码器。无候选且无有效统计依据时走低分提示。
- planner.py / agent.py：显式统计和文件清单优先；其余问题可通过 tools 参数调用模型，从 search_knowledge / library_stats / list_documents 中选一个。只允许白名单参数；身份和库 ID 均由服务端提供。规划失败退回普通检索。生成接口中断时 reset，再输出摘录。streaming.py 管理取消。
- frontend/app：官网互动示例、提问、文件管理和检索测试。sessionStorage 按标签页保留令牌；保存历史时同步保存 refs 和 trace。删除文档后历史快照仍在，原件链接失效。

## 验收

先安装 README 中依赖，设置 BROWSER_EXE。建议独立测试卷。以下脚本（除首项外）需要预先设置 DEMO_PASSWORD 并首次启动创建 demo。不要在共享生产空间跑测试。

| 命令 | 验收内容 |
|---|---|
| node scripts/v13_browser.mjs | 游客、手机布局、模型 SSE、引用、回放、清理 |
| node scripts/v12_browser.mjs | 三种文件格式、重复、失败、重试、删除、检索工作台 |
| python scripts/v11_e2e.py | BGE-M3、模型多轮、工具、停止、重生成、临时库清理 |
| python scripts/v12_data_check.py before.sqlite after.sqlite | 全部原有业务记录与索引完整性 |

V1.3 本机在 backend/tests/fixtures/rag_v11.json 的 6 份合成文档上，BGE-M3 混合检索 Hit@1 12/12、Hit@4 12/12、MRR 1.0，两条无答案样例均未召回。这里只衡量指定文档排名，不代表通用回答准确率。真实网页验收还检查 mode=model，防止将降级摘录计为模型回答。
