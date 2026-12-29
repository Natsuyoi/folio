# Folio · AI 知识工作台

**[在线体验 Folio ↗](https://folio-knowledge-demo.onrender.com)** · 无需注册，点击「免登录体验」即可提问。

试问「员工满三年享有多少天带薪年假？」并点击回答中的引用核对原文。演示站只读，休眠后首次打开可能需要等待。请勿输入敏感信息。

[English](README_EN.md) · [部署与升级](docs/deploy.md) · [架构与评测](docs/architecture.md) · [版本记录](CHANGELOG.md) · [MIT](LICENSE)

**从一个问题回到一段原文。** Folio 将文档管理、混合检索、可追溯的 Agent 工具与流式问答放在同一工作台。部署者配置模型，访客无需提供密钥。

![Folio 首页](docs/home.png)

## 一个可以复现的检索错误

当「SYNC-401 同步失败怎么办」与 SYNC-403 手册有更多共同词时，原混合检索会把错误的手册排在第一。进入本分支的「知识库管理 → 检索测试」，点击 **SYNC-401** 对比两组来源，再点 **SYNC-402** 观察未收录时的空结果。可以打开候选片段核对原文。

本地哈希向量、19 份合成文档、38 道测试题：正确文档排第一由 19/28 提升到 26/28；负例空检索由 2/10 提升到 8/10。改进仅针对标识符匹配，不代表通用问答准确率。[复现实验与失败案例](docs/retrieval.md)

## 免费部署临时演示站

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Natsuyoi/folio)

上方按钮用于**部署你自己的副本**，不是访客入口。登录 Render，核对套餐为 Free，通过表单填入 OpenAI 兼容的 `OPENAI_BASE_URL`（含 /v1）、`OPENAI_CHAT_MODEL` 和专用的 `OPENAI_API_KEY`。不要把密钥写进 Git。拿到 HTTPS 地址后可直接分享给访客。

根目录 Dockerfile 将 Next.js 静态导出与 FastAPI 合并为一个服务。演示模式仅支持游客、六份只读资料、检索测试与临时问答；不允许注册、上传或修改文件。向量使用本地哈希，不依赖 GPU。免费实例闲置 15 分钟后会休眠，首次访问可能需要等待。重启、休眠或重新部署都会清空临时数据和计数。默认每个空间 5 轮、全站每日 40 轮，不能代替供应商的消费上限。请使用低额度专用 Key。

下文介绍完整的 Docker Compose 自托管版本，支持持久化数据库、注册和文档管理。

## 一分钟体验

1. 打开已部署的首页，选择「免登录体验」。系统创建独立临时库，内含 Folio 技术手册、RAG 入门、索引笔记、员工手册与两份故障手册共六份示例，不共享 demo 账号。
2. 问「Folio 如何检索文档？」。在右侧查看证据、工具参数和耗时，点击引用打开高亮原文。首页互动示例是静态讲解，工作台才发起真实请求。
3. 问「列出当前知识库有哪些文件」或「统计文档数量」。刷新页面，回看会话与工具轨迹。
4. 进入「知识库管理 → 检索测试」，对比 BM25、向量和混合检索，观察原文、通道名次、重排分与耗时。测试检索不创建会话。
5. 访客退出会请求删除当前空间，未退出时凭证 8 小时过期，后台每 15 分钟回收过期空间。要保留资料请先注册；访客内容不会自动转入新账户。

![工作台实测](docs/answer.png)

## 本机启动

需要 Docker Compose v2。在独立目录解压源码或克隆仓库。复制配置模板，在本机填写强随机签名密钥，**不要提交 .env**。

```sh
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
# 将输出填入 .env 的 JWT_SECRET
docker compose up -d --build --wait
docker compose ps
```

打开 [本机首页](http://127.0.0.1:8080) · [登录](http://127.0.0.1:8080/?login) · [Swagger](http://127.0.0.1:8080/api/docs) · [健康检查](http://127.0.0.1:8080/api/health)。Windows 可用 PowerShell 的 `Copy-Item .env.example .env`。

模板使用本地哈希向量，无需 GPU。未配置聊天 Key 时使用原文摘录，不伪装成模型生成。接入 OpenAI 兼容服务时，在部署端设置：

```dotenv
MODEL_PROVIDER=openai
OPENAI_BASE_URL=https://your-provider.example/v1
OPENAI_CHAT_MODEL=your-model-id
OPENAI_API_KEY=
AGENT_PLANNER=true
```

服务端从环境读取密钥。可关闭规划器以兼容仅支持流式对话的接口。向量服务可独立配置；切换已有实例前请阅读[数据迁移说明](docs/deploy.md)。支持 Ollama。公网演示请使用**全新的数据卷和受限密钥**，不要复制个人工作区。

## 功能与边界

- 知识库：用户隔离、批量上传 PDF / Markdown / TXT、SHA-256 查重、分块预览、下载、重建与失败重试。PDF 需要文本层，不提供 OCR。
- 问答：追问改写、相似度阈值、RRF 融合、轻量重排、编号引用、Markdown、SSE、取消、重新生成和历史回放。引用支持核对，不代表事实核验。
- Agent：单轮最多一次受控工具规划。支持知识检索、文件清单、只读统计；失败时退回常规检索或摘录。
- 运维：SQLite WAL、单 API worker、命名卷、UTC 日配额、CI 和独立部署工作流。不是多节点服务。
- 隐私：远程生成会发送提问、相关片段、工具结果及必要历史；远程向量服务会收到分块和检索问题。只使用获准发送的资料。

![知识库管理](docs/library.png)
![检索测试](docs/lab.png)

## 开发与测试

```sh
python -m pip install -r backend/requirements.txt
python -m unittest discover -s backend/tests -v
npm ci --prefix frontend
npm run build --prefix frontend
npm ci --prefix scripts
# 设置 BROWSER_EXE 为 Chrome/Chromium 路径，在已启用真实模型的测试实例上执行
node scripts/v13_browser.mjs
```

浏览器测试会产生模型调用。账户回归脚本需要私下配置 DEMO_PASSWORD，详见[评测说明](docs/architecture.md)。部署工作流使用受保护的生产环境，不自动发布任何个人数据。
