# 部署与升级

## 全新公网实例

使用新的服务器或 Compose 项目名，例如 `docker compose -p folio-public`。不要复用个人数据卷。安装支持 BuildKit 的 Docker Compose v2，复制 .env.example 到仓库外的 /etc/folio/production.env，限制为部署账号可读。生成独立 JWT_SECRET；不要使用演示密码。公网前在提供商处配置独立、可撤销、有限额的 Key。

| 配置 | 说明 |
|---|---|
| MODEL_PROVIDER | openai 使用兼容接口，ollama 使用宿主机 Ollama |
| OPENAI_BASE_URL / OPENAI_CHAT_MODEL / OPENAI_API_KEY | 生成服务 /v1 地址、模型 ID、服务端凭据。须支持 chat/completions SSE |
| EMBEDDING_MODEL | local-hash-v1 不依赖外部模型；语义检索需替换为真实向量模型 |
| EMBEDDING_BASE_URL / EMBEDDING_API_KEY | 显式设置独立 /v1 端点时不转发聊天密钥。留空端点则复用生成配置 |
| MIN_SCORE / TOP_K | 本地哈希建议先试 0.17，BGE-M3 可从 0.52 开始；通过检索测试调整，K 为 1–10 |
| AGENT_PLANNER | true 时兼容接口可选择工具；关闭后仍保留规则统计、清单和混合检索 |
| ADVANCED_RAG | 默认 false；可单独设置 RAG_REWRITE、RAG_MULTI_QUERY、RAG_RERANK、RAG_PARENT_CHILD、RAG_COMPRESS、RAG_DEDUPLICATE、RAG_CONFIDENCE；先阅读 V1.5 评估报告 |
| RAG_STRUCTURE_SPLIT | 默认 false；仅影响之后解析或显式重解析，不自动重建已有分块 |
| AGENT_MAX_STEPS / AGENT_TIMEOUT_SECONDS / AGENT_MAX_PLANNER_CALLS | 限制单个任务的工具步骤、任务时限及规划调用次数；不构成供应商费用硬上限 |
| GUEST_ENABLED | 关闭后拒绝创建访客；已签发令牌仍有效 |
| GLOBAL_DAILY_REQUEST_LIMIT / USER_DAILY_LIMIT / GUEST_DAILY_LIMIT | UTC 每日会话轮数，全站 200、账户 30、每个游客空间 10。失败和取消也占额度 |
| EMBEDDING_DAILY_CALLS | 携带凭据的向量请求日上限，默认 600 批次 |
| NEXT_PUBLIC_API_BASE_URL / NEXT_PUBLIC_REPO_URL | 构建时传入，默认同源 /api；后者配置真实 https://github.com/ 仓库地址后显示首页链接。不能传密钥 |

```sh
docker compose -p folio-public --env-file /etc/folio/production.env config --quiet
docker compose -p folio-public --env-file /etc/folio/production.env up -d --build --wait
curl -fsS http://127.0.0.1:8080/api/health
```

### TLS 入口

将域名解析到服务器，保持内部 Nginx 监听回环 8080。宿主机 Caddy 示例（替换域名，开放 80/443）：

```caddyfile
folio.example.com {
    reverse_proxy 127.0.0.1:8080 {
        flush_interval -1
    }
}
```

在外层入口加按真实客户端 IP 的注册和访问限流；多层代理下内层可能只看到统一代理地址。通过公网域名实测 SSE 逐段返回后再发布。日额度按轮次而非账单计算，旧问答路径最多一次规划和一次生成；多步骤任务路径默认最多三次规划、一次最终生成，以及按需向量请求，实际消耗取决于供应商；游客重开可取得新空间，不能用访客额度代替提供商硬预算。单节点演示服务不含病毒扫描和 PDF 沙箱；不信任上传者时应在外层禁止上传与重解析，或另行隔离解析进程。不要开放 Docker 管理端口。

## 本地模型与数据迁移

Docker Desktop 上的 Ollama：设 MODEL_PROVIDER=ollama，OLLAMA_BASE_URL=http://host.docker.internal:11434，并填写实际已安装的聊天、向量模型名。云端对话搭配宿主机向量时设 MODEL_PROVIDER=openai、EMBEDDING_BASE_URL=http://host.docker.internal:11434/v1、EMBEDDING_MODEL=bge-m3:latest，向量 Key 留空。Linux 主机须配置容器可达的服务地址。

保留原项目名、签名密钥、卷和向量空间。更换向量模型或端点会异步重嵌入旧分块，远程端点将收到旧资料，应先获得授权。升级前暂停写入，保存旧镜像和源码，用 SQLite 在线备份，不要只拷贝 WAL 主文件：

```sh
docker compose exec -T api python -c "import sqlite3; sqlite3.connect('/data/folio.sqlite3').backup(sqlite3.connect('/tmp/folio-safe.sqlite'))"
docker compose cp api:/tmp/folio-safe.sqlite ../folio-safe.sqlite
```

保管好备份。升级新增 daily_budget 和 run_events 表，不要执行 down -v。向量空间自动升级的失败重试退避只存在当前进程内，重启或多进程不会共享；个别文档失败时其他文档可继续升级，日志仅输出通用提示。回滚先另存升级后的数据，在隔离环境以旧镜像和对应备份恢复验证，确认后切流。scripts/v13_restore.py 依赖本地私有 .run/v13/baseline.zip 与 before.sqlite，只恢复到指定的新目录，不替换线上卷。不要在已配置远程模型的实例运行旧版 Ollama 升级脚本。

## GitHub

CI 在 push / PR 执行测试和前端构建。部署工作流只允许手动触发 main，需受保护的 production 环境和专用、可信的 Linux runner（folio 标签，已安装 Docker）。首次部署和后续部署保持同一 Compose 项目名。环境文件不得放入仓库；不要让不受信任的 PR 使用生产 runner。
