import { useState, useRef, useEffect, useCallback } from "react";
import { api, request, Doc } from "../../lib/api";
import Preview from "./Preview";

export type FileRow = Doc & {
  original: boolean;
  size: number | null;
  created: string;
  updated: string;
  progress: number;
  operation: string;
  attempt: number;
  indexed: boolean;
  vectorized: boolean;
};
const states: Record<string, string> = {
  pending: "排队中",
  processing: "处理中",
  ready: "已就绪",
  failed: "失败",
};
const actions = { reparse: "重新解析", reembed: "重新向量化", retry: "重试" };
type Action = keyof typeof actions;
type Upload = { name: string; status: string; id?: string };
const isActive = (d: FileRow) => ["pending", "processing"].includes(d.state);
export default function Files({
  token,
  guest,
  lid,
  busy,
  lock,
}: {
  token: string;
  guest?: boolean;
  lid: string;
  busy: boolean;
  lock: (v: boolean) => void;
}) {
  const [docs, setDocs] = useState<FileRow[]>([]),
    [msg, toast] = useState(""),
    [search, filter] = useState(""),
    [state, status] = useState(""),
    [preview, view] = useState<FileRow>(),
    [remove, confirm] = useState<FileRow>(),
    [batch, setBatch] = useState<Upload[]>([]),
    [drag, highlight] = useState(false);
  const input = useRef<HTMLInputElement>(null),
    seq = useRef(0),
    working = useRef(false);
  const path = "/libraries/" + lid + "/documents";
  const reload = useCallback(async () => {
    const n = ++seq.current;
    try {
      const rows = await api<FileRow[]>(path, token);
      if (n === seq.current) setDocs(rows);
    } catch (e) {
      if (n === seq.current) toast((e as Error).message);
    }
  }, [path, token]);
  useEffect(() => {
    reload();
    const timer = setInterval(reload, docs.some(isActive) ? 900 : 5000);
    return () => {
      seq.current++;
      clearInterval(timer);
    };
  }, [reload, docs.some(isActive)]);
  async function run(task: () => Promise<void>) {
    if (working.current) return;
    working.current = true;
    lock(true);
    toast("");
    try {
      await task();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      await reload();
      working.current = false;
      lock(false);
    }
  }
  function upload(list: FileList | null) {
    highlight(false);
    const files = Array.from(list || []);
    if (!files.length) return;
    if (files.length > 20) {
      toast("每批最多上传 20 份文档。");
      return;
    }
    run(async () => {
      const items: Upload[] = files.map((f) => ({
        name: f.name,
        status: "等待上传",
      }));
      const update = (i: number, v: string, id?: string) => {
        items[i] = { name: files[i].name, status: v, id };
        setBatch([...items]);
      };
      setBatch([...items]);
      for (const [i, f] of files.entries()) {
        if (f.size > (guest ? 2097152 : 4194304) || !f.size) {
          update(i, "文件为空或超过大小限制");
          continue;
        }
        update(i, "上传中");
        const body = new FormData();
        body.append("file", f);
        try {
          const row = await api<FileRow>(path, token, { method: "POST", body });
          update(i, "已接收", row.id);
        } catch (e) {
          update(i, (e as Error).message);
        }
      }
      filter("");
      status("");
    });
  }
  function operate(d: FileRow, action: Action, f?: File) {
    run(async () => {
      const body = new FormData();
      if (f) body.append("file", f);
      await api("/documents/" + d.id + "/actions/" + action, token, {
        method: "POST",
        body,
      });
      toast(d.name + " · " + actions[action] + "已排队");
    });
  }
  function replacement(d: FileRow, action: Action, label: string) {
    return (
      <label className="kb-attach">
        {label}
        <input
          type="file"
          hidden
          disabled={busy}
          accept=".pdf,.md,.txt"
          aria-label={label + " " + d.name}
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) operate(d, action, f);
            e.target.value = "";
          }}
        />
      </label>
    );
  }
  const visible = docs
    .filter(
      (d) =>
        (!state || d.state === state) &&
        d.name.toLowerCase().includes(search.trim().toLowerCase()),
    )
    .reverse();
  const done = batch.filter(
    (x) => x.status !== "等待上传" && x.status !== "上传中",
  ).length;
  return (
    <>
      <div className="kb-metrics">
        {[
          ["文档总数", docs.length],
          ["已就绪", docs.filter((d) => d.state === "ready").length],
          ["文本片段", docs.reduce((n, d) => n + d.count, 0)],
          [
            "待处理 / 失败",
            docs.filter(isActive).length +
              " / " +
              docs.filter((d) => d.state === "failed").length,
          ],
        ].map(([label, n]) => (
          <div key={label}>
            <small>{label}</small>
            <b>{n}</b>
          </div>
        ))}
      </div>
      <div
        style={
          process.env.NEXT_PUBLIC_DEMO === "true"
            ? { display: "none" }
            : undefined
        }
        className={"kb-drop " + (drag ? "over" : "")}
        onDragOver={(e) => {
          e.preventDefault();
          highlight(true);
        }}
        onDragLeave={() => highlight(false)}
        onDrop={(e) => {
          e.preventDefault();
          upload(e.dataTransfer.files);
        }}
      >
        <svg
          viewBox="0 0 40 40"
          width="38"
          height="38"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.7"
        >
          <path d="M6 23v9h28v-9M20 26V6m-8 8 8-8 8 8" />
        </svg>
        <div>
          <b>拖放文件到这里，或选择多个文件</b>
          <small>
            PDF、MD、TXT ·{" "}
            {guest
              ? "单份 ≤ 2 MiB · 每日 2 份"
              : "单份 ≤ 4 MiB · 每批最多 20 份"}{" "}
            · 同库自动查重
          </small>
        </div>
        <button
          className="primary"
          disabled={busy}
          onClick={() => input.current?.click()}
        >
          选择文件
        </button>
        <input
          type="file"
          multiple
          hidden
          aria-label="批量上传"
          ref={input}
          accept=".pdf,.md,.txt"
          onChange={(e) => {
            upload(e.target.files);
            e.target.value = "";
          }}
        />
      </div>
      {batch.length > 0 && (
        <div className="kb-batch">
          <div className="kb-row">
            <b>
              上传结果　{done} / {batch.length}
            </b>
            <button disabled={busy} onClick={() => setBatch([])}>
              收起
            </button>
          </div>
          {batch.map((x, i) => (
            <div className="kb-row" key={i}>
              <span>{x.name}</span>
              <span>{x.status}</span>
            </div>
          ))}
        </div>
      )}
      {msg && (
        <p role="status" className="alert">
          {msg}
          <button onClick={() => toast("")}>×</button>
        </p>
      )}
      <div className="kb-row kb-filters">
        <h2>
          文档 <small>{visible.length} 份</small>
        </h2>
        <input
          placeholder="搜索文件名"
          value={search}
          onChange={(e) => filter(e.target.value)}
        />
        <select
          aria-label="处理状态"
          value={state}
          onChange={(e) => status(e.target.value)}
        >
          <option value="">全部状态</option>
          {Object.entries(states).map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
      </div>
      <div className="kb-list">
        {visible.map((d) => (
          <article key={d.id} className="kb-file" data-name={d.name}>
            <span className="kb-ext">
              {d.name.split(".").pop()?.toUpperCase()}
            </span>
            <div className="kb-file-name">
              <button disabled={!d.count} onClick={() => view(d)}>
                {d.name}
              </button>
              <small>
                {d.size ? Math.ceil(d.size / 1024) + " KB" : "仅存文本"} ·{" "}
                {d.count} 个片段 · 第 {d.attempt} 次处理
              </small>
            </div>
            <div>
              <span className={"kb-state " + d.state}>
                {states[d.state]}
                {isActive(d) ? " " + d.progress + "%" : ""}
              </span>
              {isActive(d) && <progress value={d.progress} max={100} />}
              {d.indexed && !isActive(d) && (
                <small>{d.vectorized ? "向量 + 关键词" : "关键词索引"}</small>
              )}
            </div>
            <div className="kb-tools">
              <button disabled={!d.count} onClick={() => view(d)}>
                预览
              </button>
              {process.env.NEXT_PUBLIC_DEMO !== "true" && (
                <>
                  {d.state === "failed" && d.original && (
                    <button disabled={busy} onClick={() => operate(d, "retry")}>
                      重试
                    </button>
                  )}
                  {d.state === "failed" &&
                    !d.count &&
                    replacement(d, "retry", "换文件重试")}
                  {d.count > 0 && !isActive(d) && (
                    <>
                      {d.original ? (
                        <button
                          disabled={busy}
                          onClick={() => operate(d, "reparse")}
                        >
                          重新解析
                        </button>
                      ) : (
                        replacement(d, "reparse", "补原件解析")
                      )}
                      <button
                        disabled={busy}
                        onClick={() => operate(d, "reembed")}
                      >
                        重新向量化
                      </button>
                    </>
                  )}
                  <button
                    className="danger"
                    disabled={busy}
                    onClick={() => confirm(d)}
                  >
                    删除
                  </button>
                </>
              )}
            </div>
            {d.error && (
              <small className="kb-error">
                {d.error}
                {d.count ? " 已保留上次成功索引。" : ""}
              </small>
            )}
          </article>
        ))}
        {!visible.length && (
          <div className="kb-empty">
            {docs.length
              ? "没有匹配的文档"
              : "还没有文档。上传后即可在「检索测试」中查看命中片段。"}
          </div>
        )}
      </div>
      {preview && (
        <Preview doc={preview} close={() => view(undefined)} token={token} />
      )}
      {remove && (
        <div className="overlay">
          <section role="dialog" aria-modal className="modal">
            <h2>删除文档？</h2>
            <p>
              删除「{remove.name}
              」及其原件与索引。历史回答中的引用快照仍会保留。
            </p>
            <div>
              <button disabled={busy} onClick={() => confirm(undefined)}>
                取消
              </button>
              <button
                disabled={busy}
                className="primary"
                onClick={() =>
                  run(async () => {
                    await request("/documents/" + remove.id, token, {
                      method: "DELETE",
                    });
                    confirm(undefined);
                    toast("已删除 " + remove.name);
                  })
                }
              >
                确认删除
              </button>
            </div>
          </section>
        </div>
      )}
    </>
  );
}
