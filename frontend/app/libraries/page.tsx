"use client";
import { useEffect, useState } from "react";
import Brand from "../../components/Brand";
import { api, Auth, Lib, request } from "../../lib/api";
import Files from "./Files";
import Lab from "./Lab";
import Compare from "./Compare";
import "./library.css";

const labels = {
  create: "新建知识库",
  rename: "重命名知识库",
  delete: "删除知识库",
};
export default function Libraries() {
  const [auth, setAuth] = useState<Auth>(),
    [libs, setLibs] = useState<Lib[]>([]),
    [id, select] = useState(""),
    [tab, setTab] = useState("files"),
    [dialog, show] = useState<keyof typeof labels>(),
    [message, notify] = useState(""),
    [busy, lock] = useState(false),
    [loaded, ready] = useState(false);
  const selected = libs.find((l) => l.id === id);
  function choose(v: string) {
    select(v);
    notify("");
    history.replaceState(null, "", "/libraries?library=" + v);
  }
  useEffect(() => {
    const expire = () => {
      sessionStorage.removeItem("folio");
      location.replace("/");
    };
    let a: Auth;
    try {
      a = JSON.parse(sessionStorage.getItem("folio") || "null");
      if (!a?.token) return expire();
    } catch {
      return expire();
    }
    setAuth(a);
    window.addEventListener("expired", expire);
    api<Lib[]>("/libraries", a.token)
      .then((items) => {
        setLibs(items);
        const wanted = new URLSearchParams(location.search).get("library");
        if (new URLSearchParams(location.search).get("tab") === "compare")
          setTab("compare");
        choose(items.find((x) => x.id === wanted)?.id || items[0]?.id || "");
        ready(true);
      })
      .catch((e) => notify(e.message));
    return () => window.removeEventListener("expired", expire);
  }, []);
  if (!auth)
    return (
      <main className="loading">
        <Brand />
      </main>
    );
  async function save(form: FormData) {
    if (!dialog || !auth || busy) return;
    lock(true);
    notify("");
    try {
      if (dialog === "delete") {
        await request("/libraries/" + id, auth.token, { method: "DELETE" });
        const next = libs.filter((l) => l.id !== id);
        setLibs(next);
        choose(next[0]?.id || "");
      } else {
        const edit = dialog === "rename";
        const item = await api<Lib>(
          "/libraries" + (edit ? "/" + id : ""),
          auth.token,
          {
            method: edit ? "PATCH" : "POST",
            body: JSON.stringify({ name: form.get("name") }),
          },
        );
        setLibs(
          edit ? libs.map((l) => (l.id === id ? item : l)) : [...libs, item],
        );
        choose(item.id);
        setTab("files");
      }
    } catch (e) {
      notify((e as Error).message);
    } finally {
      lock(false);
      show(undefined);
    }
  }
  return (
    <div className="kb">
      <header className="kb-head">
        <Brand />
        <nav>
          <button
            disabled={busy}
            onClick={() => location.assign("/?library=" + id)}
          >
            知识问答
          </button>
          <b>知识库管理</b>
        </nav>
        <span className="account">
          {auth.username}　·　{auth.guest ? "临时空间" : "私有空间"}
        </span>
      </header>
      <div className={auth.guest ? "kb-frame kb-single" : "kb-frame"}>
        <aside className="kb-libs">
          <div className="kb-row">
            <h2>我的知识库</h2>
            <span>{libs.length}</span>
          </div>
          <button
            className="kb-add"
            disabled={busy}
            hidden={auth.guest}
            onClick={() => show("create")}
          >
            ＋ 新建知识库
          </button>
          <div className="kb-collection">
            {libs.map((l) => (
              <button
                key={l.id}
                disabled={busy}
                title={l.name}
                aria-pressed={l.id === id}
                onClick={() => choose(l.id)}
              >
                <span>▤</span> {l.name}
              </button>
            ))}
          </div>
        </aside>
        <main className="kb-main">
          {message && (
            <p className="alert" role="alert">
              {message}
            </p>
          )}
          {selected ? (
            <>
              <div className="kb-row kb-title">
                <div>
                  <div className="eyebrow">FOLIO　/　LIBRARY</div>
                  <h1>{selected.name}</h1>
                </div>
                <div
                  className="kb-actions"
                  style={
                    process.env.NEXT_PUBLIC_DEMO === "true"
                      ? { display: "none" }
                      : undefined
                  }
                >
                  <button disabled={busy} onClick={() => show("rename")}>
                    重命名
                  </button>
                  <button
                    disabled={busy}
                    hidden={auth.guest}
                    onClick={() => show("delete")}
                  >
                    删除库
                  </button>
                </div>
              </div>
              <div className="kb-tabs">
                {[
                  ["files", "文档管理"],
                  ["compare", "文档对比"],
                  ["lab", "检索测试"],
                ].map(([key, label]) => (
                  <button
                    key={key}
                    disabled={busy}
                    aria-pressed={tab === key}
                    onClick={() => setTab(key)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {tab === "files" ? (
                <Files
                  guest={auth.guest}
                  key={id}
                  token={auth.token}
                  lid={id}
                  busy={busy}
                  lock={lock}
                />
              ) : tab === "compare" ? (
                <Compare
                  key={id}
                  token={auth.token}
                  lid={id}
                  guest={auth.guest}
                />
              ) : (
                <Lab key={id} token={auth.token} lid={id} guest={auth.guest} />
              )}
            </>
          ) : (
            loaded && (
              <div className="kb-empty">
                <h2>还没有知识库</h2>
                <button
                  className="primary"
                  hidden={auth.guest}
                  onClick={() => show("create")}
                >
                  创建第一个知识库
                </button>
              </div>
            )
          )}
        </main>
      </div>
      {dialog && (
        <div className="overlay">
          <form
            className="modal"
            role="dialog"
            aria-modal
            onSubmit={(e) => {
              e.preventDefault();
              save(new FormData(e.currentTarget));
            }}
          >
            <h2>{labels[dialog]}</h2>
            {dialog === "delete" ? (
              <p>
                确定删除「{selected?.name}
                」？库内文档、索引和会话将一并删除，无法撤销。
              </p>
            ) : (
              <input
                autoFocus
                name="name"
                required
                maxLength={80}
                placeholder="知识库名称"
                defaultValue={dialog === "rename" ? selected?.name : ""}
              />
            )}
            <div>
              <button
                disabled={busy}
                type="button"
                onClick={() => show(undefined)}
              >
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
