"use client";
import { useEffect, useRef, useState } from "react";
import {
  api,
  request,
  consume,
  Auth,
  Lib,
  Doc,
  Thread,
  Turn,
} from "../lib/api";
import Showcase from "../components/Showcase";
import Brand from "../components/Brand";
import Answer from "../components/Answer";
import SourceReader from "../components/SourceReader";
import Evidence from "../components/Evidence";

const post = (body: unknown) => ({
  method: "POST",
  body: JSON.stringify(body),
});
const err = (e: unknown) =>
  e instanceof Error ? e.message : "请求失败，请重试。";
const modes: Record<string, string> = {
  model: "模型回答",
  extract: "原文摘录",
  fallback: "模型降级 · 原文摘录",
  low_score: "依据不足",
  pending: "生成中",
};
export default function Home() {
  const [login, openLogin] = useState(false);
  const [dark, setDark] = useState(false);
  useEffect(() => {
    const enabled = localStorage.getItem("folio-theme") === "dark";
    setDark(enabled);
    document.documentElement.dataset.theme = enabled ? "dark" : "light";
  }, []);
  function toggleTheme() {
    const next = !dark;
    setDark(next);
    document.documentElement.dataset.theme = next ? "dark" : "light";
    localStorage.setItem("folio-theme", next ? "dark" : "light");
  }
  const [auth, A] = useState<Auth | null>(null),
    [loaded, L] = useState(false),
    [reg, R] = useState(false),
    [msg, M] = useState(""),
    [waiting, W] = useState(false);
  useEffect(() => {
    try {
      const v = sessionStorage.getItem("folio");
      if (v) A(JSON.parse(v));
    } catch {}
    openLogin(process.env.NEXT_PUBLIC_DEMO!=="true" && new URLSearchParams(location.search).has("login"));
    L(true);
    const expired = () => {
      sessionStorage.removeItem("folio");
      A(null);
      M("登录已过期，请重新登录。");
    };
    window.addEventListener("expired", expired);
    return () => window.removeEventListener("expired", expired);
  }, []);
  if (!loaded)
    return (
      <main className="loading">
        <Brand />
      </main>
    );
  if (auth)
    return (
      <Desk
        auth={auth}
        dark={dark}
        toggleTheme={toggleTheme}
        logout={() => {
          if (auth.guest)
            void request("/auth/guest", auth.token, {
              method: "DELETE",
              keepalive: true,
            }).catch(() => {});
          openLogin(false);
          window.history.replaceState(null, "", "/");
          sessionStorage.removeItem("folio");
          A(null);
          M("");
        }}
      />
    );
  if (!login)
    return (
      <Showcase
        login={() => {
          M("");
          openLogin(true);
        }}
        waiting={waiting}
        error={msg}
        enter={async () => {
          W(true);
          M("");
          try {
            const a = await api<Auth>("/auth/guest", "", post({}));
            sessionStorage.setItem("folio", JSON.stringify(a));
            A(a);
          } catch (e) {
            M(err(e));
            window.scrollTo(0, 0);
          } finally {
            W(false);
          }
        }}
      />
    );
  return (
    <main className="login">
      <div className="login-hero">
        <Brand />
        <div>
          <div className="eyebrow">PRIVATE KNOWLEDGE WORKSPACE</div>
          <h1>
            让回答，
            <br />
            有据可查<span>。</span>
          </h1>
          <p>
            把散落的文档放在一处。
            <br />
            与知识库对话，沿着引用找到原文。
          </p>
        </div>
        <div className="folio-spines" aria-hidden>
          <i>01 / SOURCES</i>
          <i>02 / INDEX</i>
          <i>03 / ANSWERS</i>
        </div>
      </div>
      <form
        className="login-form"
        onSubmit={async (e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          W(true);
          M("");
          try {
            const a = await api<Auth>(
              "/auth/" + (reg ? "register" : "login"),
              "",
              post(Object.fromEntries(f)),
            );
            sessionStorage.setItem("folio", JSON.stringify(a));
            A(a);
          } catch (e) {
            M(err(e));
          } finally {
            W(false);
          }
        }}
      >
        <a href="/" className="link">
          ← 返回首页
        </a>
        <div className="eyebrow">FOLIO / ACCESS</div>
        <h2>{reg ? "创建账户" : "登录工作台"}</h2>
        <label>
          用户名
          <input
            required
            name="username"
            pattern="[A-Za-z0-9_\-]{3,40}"
            placeholder="3–40 位字母、数字、下划线或短横线"
            autoComplete="username"
          />
        </label>
        <label>
          密码
          <input
            required
            type="password"
            name="password"
            minLength={8}
            maxLength={128}
            placeholder="至少 8 位"
            autoComplete={reg ? "new-password" : "current-password"}
          />
        </label>
        {msg && (
          <p role="alert" className="alert">
            {msg}
          </p>
        )}
        <button className="primary" disabled={waiting}>
          {waiting ? "处理中…" : reg ? "注册并进入 →" : "登录 →"}
        </button>
        <button
          type="button"
          className="link"
          onClick={() => {
            R(!reg);
            M("");
          }}
        >
          {reg ? "已有账户？登录" : "没有账户？创建账户"}
        </button>
      </form>
    </main>
  );
}
function Desk({ auth, logout, dark, toggleTheme }: { auth: Auth; logout: () => void; dark: boolean; toggleTheme: () => void }) {
  const token = auth.token,
    [libs, setLibs] = useState<Lib[]>([]),
    [lid, sel] = useState(""),
    [threads, ST] = useState<Thread[]>([]),
    [tid, T] = useState(""),
    [docs, D] = useState<Doc[]>([]),
    [turns, U] = useState<Turn[]>([]),
    [focus, F] = useState(""),
    [question, Q] = useState(""),
    [tool, Tool] = useState(false),
    [agentMode, setAgentMode] = useState(false),
    [busy, B] = useState(false),
    [notice, N] = useState(""),
    [dialog, G] = useState(""),
    [name, Name] = useState(""),
    [menu, Menu] = useState(false);
  const file = useRef<HTMLInputElement>(null),
    bottom = useRef<HTMLDivElement>(null),
    gen = useRef(0),
    locked = useRef(false),
    ctrl = useRef<AbortController | null>(null);
  const [source, showSource] = useState(""),
    [liveTurn, setLiveTurn] = useState("");
  const [runtime, setRuntime] = useState("");
  const lib = libs.find((x) => x.id === lid),
    selected = turns.find((x) => x.id === focus) || turns[turns.length - 1];
  useEffect(() => {
    let live = true;
    api<{
      provider: string;
      model: string | null;
      embedding: string;
      version: string;
    }>("/runtime", token)
      .then((x) => {
        if (live)
          setRuntime(
            `V${x.version}  ·  ${x.model ? (x.provider === "ollama" ? "Ollama" : "OpenAI 兼容") + " / " + x.model : "原文摘录"}  ·  ${x.embedding}`,
          );
      })
      .catch(() => {});
    api<Lib[]>("/libraries", token)
      .then((ls) => {
        if (live) {
          setLibs(ls);
          const wanted = new URLSearchParams(location.search).get("library");
          sel(ls.find((l) => l.id === wanted)?.id || ls[0]?.id || "");
        }
      })
      .catch((e) => N(err(e)));
    return () => {
      live = false;
      ctrl.current?.abort();
    };
  }, [token]);
  useEffect(() => {
    let live = true;
    if (!lid) return;
    const refresh = () =>
      api<Doc[]>("/libraries/" + lid + "/documents", token)
        .then((x) => {
          if (live) D(x);
        })
        .catch((e) => {
          if (live) N(err(e));
        });
    refresh();
    const timer = setInterval(refresh, 2500);
    api<Thread[]>("/libraries/" + lid + "/threads", token)
      .then((x) => {
        if (live) {
          ST(x);
          if (x[0] && !locked.current) openThread(x[0].id);
        }
      })
      .catch((e) => N(err(e)));
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [lid, token]);
  useEffect(() => {
    if (busy) bottom.current?.scrollIntoView({ block: "nearest" });
  }, [turns, busy]);
  function reset() {
    gen.current++;
    T("");
    F("");
    U([]);
    Q("");
    N("");
    Menu(false);
  }
  function switchLib(id: string) {
    if (lid === id) return;
    reset();
    ST([]);
    D([]);
    sel(id);
  }
  async function openThread(id: string) {
    const n = ++gen.current;
    T(id);
    F("");
    U([]);
    N("");
    Menu(false);
    try {
      const x = await api<Turn[]>("/threads/" + id + "/turns", token);
      if (gen.current === n) U(x);
    } catch (e) {
      if (gen.current === n) N(err(e));
    }
  }
  function changeDialog(type: string) {
    G(type);
    Name(type === "rename" ? lib?.name || "" : "");
  }
  async function manage() {
    if (locked.current) return;
    locked.current = true;
    B(true);
    try {
      if (dialog === "delete") {
        await request("/libraries/" + lid, token, { method: "DELETE" });
        const ls = libs.filter((x) => x.id !== lid);
        setLibs(ls);
        switchLib(ls[0]?.id || "");
      } else if (dialog === "rename") {
        const row = await api<Lib>("/libraries/" + lid, token, {
          method: "PATCH",
          body: JSON.stringify({ name }),
        });
        setLibs(libs.map((x) => (x.id === lid ? row : x)));
      } else {
        const row = await api<Lib>("/libraries", token, post({ name }));
        setLibs([...libs, row]);
        switchLib(row.id);
      }
      G("");
    } catch (e) {
      N(err(e));
      G("");
    } finally {
      locked.current = false;
      B(false);
    }
  }
  async function upload(f?: File) {
    if (!f || locked.current) return;
    locked.current = true;
    B(true);
    try {
      const form = new FormData();
      form.append("file", f);
      const row = await api<Doc>("/libraries/" + lid + "/documents", token, {
        method: "POST",
        body: form,
      });
      D((prev) => [...prev.filter((x) => x.id !== row.id), row]);
      N("文档已加入处理队列。");
    } catch (e) {
      N(err(e));
    } finally {
      locked.current = false;
      B(false);
      if (file.current) file.current.value = "";
    }
  }
  async function send(q = question, retryOf?: string) {
    q = q.trim();
    if (!q || !lid || locked.current) return;
    locked.current = true;
    gen.current++;
    B(true);
    N("");
    Q("");
    F("");
    let id = tid;
    const abort = new AbortController();
    ctrl.current = abort;
    const tmp: Turn = {
      id: "live",
      question: q,
      answer: "",
      refs: [],
      trace: null,
      mode: "pending",
      state: "running",
    };
    const patch = (fn: (t: Turn) => Turn) =>
      U((prev) => prev.map((t) => (t.id === "live" ? fn(t) : t)));
    try {
      if (!id) {
        const row = await api<Thread>(
          "/libraries/" + lid + "/threads",
          token,
          post({ name: q.slice(0, 50) }),
        );
        id = row.id;
        T(id);
        ST((prev) => [row, ...prev.filter((t) => t.id !== row.id)]);
      }
      U((prev) => [...prev, tmp]);
      const resp = await request("/threads/" + id + "/stream", token, {
        ...post({ question: q, use_tool: tool, retry_of: retryOf, agent_mode: agentMode }),
        signal: abort.signal,
      });
      await consume(resp, (e, d) => {
        if (e === "start") setLiveTurn(d.id);
        if (e === "retrieval" && d.query !== q) N("本轮检索：" + d.query);
        if (e === "step") patch(t => ({...t,steps:[...(t.steps || []),d]}));
        if (e === "citations") patch((t) => ({ ...t, refs: d }));
        if (e === "delta") patch((t) => ({ ...t, answer: t.answer + d.text }));
        if (e === "tool_start" || e === "tool_end")
          patch((t) => ({ ...t, trace: d }));
        if (e === "reset") {
          patch((t) => ({ ...t, answer: "" }));
          N(d.message);
        }
        if (e === "notice") N(d.message);
        if (e === "error") throw Error(d.error.message);
        if (e === "done")
          patch((t) => ({
            ...t,
            id: d.id,
            mode: d.mode,
            state: d.state || "complete",
          }));
      });
    } catch (e) {
      N(err(e));
      patch((t) => ({
        ...t,
        id: "failed-" + Date.now(),
        state: "interrupted",
        mode: "",
      }));
    } finally {
      setLiveTurn("");
      ctrl.current = null;
      locked.current = false;
      B(false);
    }
  }
  return (
    <div className="shell">
      <aside className={"rail " + (menu ? "expanded" : "")}>
        <Brand />
        <span className="rail-caption">KNOWLEDGE WORKSPACE</span>
        <button disabled={busy || !lid} className="newchat" onClick={reset}>
          ＋ 新建会话
        </button>
        <div className="rail-label">
          知识库{" "}
          <button
            hidden={auth.guest}
            aria-label="创建知识库"
            disabled={busy}
            onClick={() => changeDialog("create")}
          >
            ＋
          </button>
        </div>
        {libs.map((l) => (
          <button
            key={l.id}
            disabled={busy}
            className={"navitem " + (l.id === lid ? "active" : "")}
            onClick={() => switchLib(l.id)}
          >
            <span>▤</span>
            {l.name}
          </button>
        ))}
        <button className={"navitem " + (!agentMode ? "chosen" : "")} disabled={busy} onClick={()=>setAgentMode(false)}>AI 对话</button>
        <button className={"navitem " + (agentMode ? "chosen" : "")} disabled={busy} onClick={()=>setAgentMode(true)}>智能体任务 <small>V1.5</small></button>
        <button className="navitem" disabled={busy} onClick={()=>location.assign("/evaluation/")}>检索评估　↗</button>
        <button className="navitem" disabled={busy} onClick={()=>location.assign("/monitoring/")}>运行监控　↗</button>
        <button className="theme-toggle" onClick={toggleTheme} aria-pressed={dark}>{dark ? "☀ 切换浅色" : "☾ 切换深色"}</button>
        <button className="navitem" disabled={busy||!lid} onClick={()=>location.assign("/libraries?tab=compare&library="+lid)}>文档对比　↗</button>
        <div className="rail-label mt-7">会话历史</div>
        {threads.length ? (
          threads.map((t) => (
            <button
              disabled={busy}
              key={t.id}
              className={"navitem history " + (t.id === tid ? "chosen" : "")}
              onClick={() => openThread(t.id)}
            >
              ◌　{t.title}
            </button>
          ))
        ) : (
          <small>还没有会话</small>
        )}
        <footer>
          <b className="avatar">{auth.username[0].toUpperCase()}</b>
          <div>
            <strong>{auth.username}</strong>
            <small>{auth.guest ? "临时空间 · 8 小时" : "个人工作区"}</small>
          </div>
          <button disabled={busy} onClick={logout}>
            退出
          </button>
        </footer>
      </aside>
      <div className="stage">
        <header>
          <button className="mobile" onClick={() => Menu(!menu)}>
            ☰ 导航
          </button>
          <span>
            工作区　/　<b>{lib?.name || "知识库"}</b>
          </span>
          <button
            className="private"
            disabled={busy}
            onClick={() => location.assign("/libraries?library=" + lid)}
          >
            知识库管理 ↗
          </button>
        </header>
        <div className="bodygrid">
          <main className="conversation">
            <div className="sheet-head">
              <div>
                <div className="eyebrow">FOLIO　 /　 WORKSPACE</div>
                <h1>
                  {agentMode ? "智能体任务" : "知识问答"}<span>.</span>
                </h1>
                <p>{runtime || "从文档出发，追溯每一条回答。"}</p>
              </div>
              {lib && !auth.guest && (
                <div className="actions">
                  <button
                    disabled={busy}
                    onClick={() => changeDialog("rename")}
                  >
                    重命名
                  </button>
                  <button
                    disabled={busy}
                    onClick={() => changeDialog("delete")}
                  >
                    删除库
                  </button>
                </div>
              )}
            </div>
            <div className="messages">
              {!turns.length ? (
                <div className="intro">
                  <span className="bookicon">✦</span>

                  <h2>{lib ? "今天想了解什么？" : "创建你的第一个知识库"}</h2>
                  <p>
                    {lib
                      ? auth.guest
                        ? "选一个示例开始，也可以直接提问。退出后清除访客资料。"
                        : "输入问题，或上传一份文档开始检索。"
                      : "创建私有知识库，然后上传 PDF、Markdown 或文本文件。"}
                  </p>
                  {lib ? (
                    <div className="chips">
                      {(auth.guest
                        ? [
                            "Folio 如何检索文档？",
                            "RAG 是什么？",
                            "B+ 树为什么适合范围扫描？",
                            "列出当前知识库有哪些文件",
                          ]
                        : ["设备领取时间是什么？", "统计当前知识库的文档数量"]
                      ).map((q) => (
                        <button disabled={busy} onClick={() => send(q)} key={q}>
                          {q} ↗
                        </button>
                      ))}
                    </div>
                  ) : (
                    <button
                      className="primary"
                      onClick={() => changeDialog("create")}
                    >
                      ＋ 创建知识库
                    </button>
                  )}
                </div>
              ) : (
                turns.map((t) => (
                  <article className="turn" key={t.id}>
                    <div className="ask">
                      <p>{t.question}</p>
                    </div>
                    <div className="response">
                      <div className="answer-head">
                        <b className="agentmark">F</b>
                        <strong>Folio Agent</strong>
                        <span>
                          {t.state === "complete"
                            ? modes[t.mode]
                            : t.state === "running"
                              ? "生成中"
                              : t.state === "interrupted"
                                ? "已停止"
                                : "未完成"}
                        </span>
                      </div>
                      <Answer
                        refs={t.refs}
                        read={showSource}
                        body={
                          t.answer ||
                          (t.state === "running"
                            ? "正在检索知识库…"
                            : "生成已停止")
                        }
                      />
                      {!busy && (
                        <button
                          className="sourcebtn"
                          onClick={() =>
                            navigator.clipboard?.writeText(t.answer).then(
                              () => N("已复制回答"),
                              () => N("请手动复制"),
                            )
                          }
                        >
                          复制
                        </button>
                      )}
                      {!busy && t.id !== "live" && (
                        <button
                          className="sourcebtn"
                          onClick={() =>
                            send(
                              t.question,
                              t.id.startsWith("failed-") ? undefined : t.id,
                            )
                          }
                        >
                          重新生成
                        </button>
                      )}
                      <button className="sourcebtn" onClick={() => F(t.id)}>
                        ▧　{t.refs.length} 条引用　
                        {t.trace ? "· 1 次工具调用" : ""}　↗
                      </button>
                    </div>
                  </article>
                ))
              )}
              <div ref={bottom} />
            </div>
            <div className="composer-wrap">
              {notice && (
                <div role="status" className="alert">
                  {notice}
                  <button aria-label="关闭提示" onClick={() => N("")}>
                    ×
                  </button>
                </div>
              )}
              <form
                className="composer"
                onSubmit={(e) => {
                  e.preventDefault();
                  send();
                }}
              >
                <textarea
                  aria-label="问题"
                  placeholder="基于当前知识库提问…"
                  disabled={!lib || busy}
                  maxLength={3000}
                  value={question}
                  onChange={(e) => Q(e.target.value)}
                  onKeyDown={(e) => {
                    if (
                      e.key === "Enter" &&
                      !e.shiftKey &&
                      !e.nativeEvent.isComposing
                    ) {
                      e.preventDefault();
                      send();
                    }
                  }}
                />
                <div>
                  <label>
                    <input type="checkbox" checked={agentMode} disabled={busy} onChange={(e)=>setAgentMode(e.target.checked)} /> 多步骤任务
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={tool}
                      disabled={busy}
                      onChange={(e) => Tool(e.target.checked)}
                    />{" "}
                    调用统计工具
                  </label>
                  {liveTurn ? (
                    <button
                      type="button"
                      className="primary"
                      onClick={() =>
                        api("/turns/" + liveTurn + "/stop", token, {
                          method: "POST",
                        }).catch((e) => N(err(e)))
                      }
                    >
                      停止生成
                    </button>
                  ) : (
                    <button
                      className="primary"
                      disabled={!lib || !question.trim() || busy}
                    >
                      {busy ? "处理中" : "发送"} ↑
                    </button>
                  )}
                </div>
              </form>
              <small className="hint">
                {runtime.includes("OpenAI")
                  ? "问题与相关片段将发送至外部模型，请勿提交敏感信息。"
                  : "Enter 发送　·　Shift + Enter 换行"}
              </small>
            </div>
          </main>
          {source && (
            <SourceReader
              cid={source}
              token={token}
              close={() => showSource("")}
            />
          )}
          <Evidence
            guest={auth.guest}
            read={showSource}
            turn={selected}
            docs={docs}
            busy={busy || !lid}
            upload={() => file.current?.click()}
          />
          <input
            type="file"
            hidden
            ref={file}
            accept=".pdf,.md,.txt"
            onChange={(e) => upload(e.target.files?.[0])}
          />
        </div>
      </div>
      {dialog && (
        <div className="overlay">
          <form
            role="dialog"
            aria-modal="true"
            className="modal"
            onSubmit={(e) => {
              e.preventDefault();
              manage();
            }}
          >
            <div className="eyebrow">LIBRARY SETTINGS</div>
            <h2>
              {
                {
                  create: "创建知识库",
                  rename: "重命名知识库",
                  delete: "删除知识库？",
                }[dialog]
              }
            </h2>
            {dialog === "delete" ? (
              <p>「{lib?.name}」中的文档、向量和会话将一并删除，无法撤销。</p>
            ) : (
              <input
                autoFocus
                required
                maxLength={80}
                placeholder="知识库名称"
                value={name}
                onChange={(e) => Name(e.target.value)}
              />
            )}
            <div>
              <button type="button" disabled={busy} onClick={() => G("")}>
                取消
              </button>
              <button className="primary" disabled={busy}>
                {dialog === "delete" ? "确认删除" : "保存"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
