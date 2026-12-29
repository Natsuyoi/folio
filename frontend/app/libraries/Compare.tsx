import { useEffect, useRef, useState } from "react";
import { api, consume, request, Doc } from "../../lib/api";
import SourceReader from "../../components/SourceReader";
import "./compare.css";

type Cell = {
  value: string;
  quote: string;
  id: string;
  page: number;
  seq: number;
  method: string;
} | null;
type Row = { field: string; cells: Cell[]; status: string };
type Step = { label: string; ms: number; chunks?: number; selected?: number };
const short = (n: string) => n.replace(/\.(txt|md|pdf)$/i, "");
const md = (s: string) =>
  s.replace(/[\\|`*_<>\[\]#]/g, "\\$&").replace(/[\r\n]/g, " ");

function download(names: string[], rows: Row[]) {
  const notes: string[] = [];
  const lines = [
    "# 文档对比",
    "",
    "|字段|" + names.map(md).join("|") + "|原文比较|",
    "|---|" + "---|".repeat(names.length + 1),
  ];
  for (const row of rows) {
    const values = row.cells.map((c, i) => {
      if (!c) return "待核对";
      notes.push(
        notes.length +
          1 +
          ". " +
          md(names[i]) +
          " · 第 " +
          c.page +
          " 页 · 片段 " +
          c.seq +
          " · " +
          c.method +
          "：" +
          md(c.quote),
      );
      return md(c.value) + " [" + notes.length + "]";
    });
    lines.push(
      "|" + md(row.field) + "|" + values.join("|") + "|" + row.status + "|",
    );
  }
  const url = URL.createObjectURL(
    new Blob([[...lines, "", "## 证据", "", ...notes].join("\n")], {
      type: "text/markdown;charset=utf-8",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = "Folio-文档对比.md";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export default function Compare({
  token,
  lid,
  guest,
}: {
  token: string;
  lid: string;
  guest?: boolean;
}) {
  const [docs, setDocs] = useState<Doc[]>([]),
    [ids, pick] = useState<string[]>([]),
    [fields, edit] = useState("付款条件、交付周期、质保期、违约责任");
  const [rows, result] = useState<Row[]>([]),
    [steps, trace] = useState<Step[]>([]),
    [names, named] = useState<string[]>([]);
  const [source, read] = useState(""),
    [error, fail] = useState(""),
    [busy, lock] = useState(false),
    [assist, toggle] = useState(false),
    [only, diff] = useState(false),
    [loaded, ready] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => {
    let live = true;
    api<Doc[]>("/libraries/" + lid + "/documents", token)
      .then((list) => {
        if (!live) return;
        const usable = list.filter((d) => d.state === "ready" && d.count > 0);
        setDocs(usable);
        ready(true);
        if (guest)
          pick(
            usable
              .filter((d) => d.name.endsWith("采购方案.md"))
              .slice(0, 3)
              .map((d) => d.id),
          );
      })
      .catch((e) => fail(e.message));
    return () => {
      live = false;
      controller.current?.abort();
    };
  }, [lid, token, guest]);
  const criteria = Array.from(
    new Set(
      fields
        .split(/[,，、;；\n]/)
        .map((s) => s.trim())
        .filter(Boolean),
    ),
  );
  const valid =
    ids.length >= 2 &&
    criteria.length >= 1 &&
    criteria.length <= 6 &&
    criteria.every((s) => s.length <= 40);
  async function run() {
    if (busy || !valid) return;
    const ctrl = new AbortController();
    controller.current = ctrl;
    lock(true);
    trace([]);
    fail("");
    diff(false);
    try {
      const response = await request("/libraries/" + lid + "/compare", token, {
        method: "POST",
        signal: ctrl.signal,
        body: JSON.stringify({ documents: ids, fields: criteria, assist }),
      });
      await consume(response, (event, data) => {
        if (event === "plan") named(data.documents);
        if (event === "step") trace((s) => [...s, data]);
        if (event === "error") throw Error(data.message);
        if (event === "done") result(data.rows);
      });
    } catch (e) {
      fail(ctrl.signal.aborted ? "已停止对比" : (e as Error).message);
    } finally {
      lock(false);
      controller.current = null;
    }
  }
  const changed = rows.filter((r) => r.status !== "相同");
  return (
    <section className="cmp">
      <div className="cmp-top">
        <div>
          <h2>{rows.length ? "对比结果" : "选择要对比的资料"}</h2>
          <small>
            {rows.length
              ? names.length +
                " 份文档 · " +
                rows.filter((r) => r.status === "不同").length +
                " 项文字不同 · " +
                rows.filter((r) => r.cells.includes(null)).length +
                " 项缺少证据"
              : "选择 2–3 份已就绪文档，按字段并排核对原文。"}
          </small>
        </div>
        {rows.length > 0 && (
          <div className="cmp-buttons">
            <button
              onClick={() => {
                result([]);
                trace([]);
              }}
            >
              重新选择
            </button>
            <button className="primary" onClick={() => download(names, rows)}>
              导出 Markdown ↓
            </button>
          </div>
        )}
      </div>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      {!rows.length ? (
        <fieldset disabled={busy}>
          <div className="cmp-list">
            {docs.map((d) => (
              <label key={d.id}>
                <input
                  type="checkbox"
                  checked={ids.includes(d.id)}
                  disabled={!ids.includes(d.id) && ids.length >= 3}
                  onChange={(e) =>
                    pick(
                      e.target.checked
                        ? [...ids, d.id]
                        : ids.filter((i) => i !== d.id),
                    )
                  }
                />
                <span>{short(d.name)}</span>
              </label>
            ))}
          </div>
          {loaded && docs.length < 2 && (
            <p>请先在文档管理中准备至少两份已就绪资料。</p>
          )}
          <label className="cmp-fields">
            对比字段 <small>用顿号分隔，最多 6 项，每项不超过 40 字</small>
            <input value={fields} onChange={(e) => edit(e.target.value)} />
          </label>
          <label>
            <input
              type="checkbox"
              checked={assist}
              onChange={(e) => toggle(e.target.checked)}
            />{" "}
            模型辅助选句
          </label>
          <small>
            {assist
              ? "占用一轮额度。未确定的字段和候选原句会发送给已配置的模型。"
              : "仅在服务器本地提取原句，不调用模型。"}
          </small>
          {!busy && (
            <button className="primary" disabled={!valid} onClick={run}>
              开始对比 →
            </button>
          )}
        </fieldset>
      ) : (
        <>
          <label>
            <input
              type="checkbox"
              checked={only}
              onChange={(e) => diff(e.target.checked)}
            />{" "}
            隐藏相同项
          </label>
          <div className="cmp-table">
            <div
              className="cmp-line cmp-header"
              style={{
                gridTemplateColumns:
                  "130px repeat(" + names.length + ",minmax(0,1fr))",
              }}
            >
              <b>字段</b>
              {names.map((n, i) => (
                <b key={i}>{short(n)}</b>
              ))}
            </div>
            {(only ? changed : rows).map((r) => (
              <div
                className="cmp-line"
                key={r.field}
                style={{
                  gridTemplateColumns:
                    "130px repeat(" + names.length + ",minmax(0,1fr))",
                }}
              >
                <div>
                  <b>{r.field}</b>
                  <small data-state={r.status}>{r.status}</small>
                </div>
                {r.cells.map((c, i) => (
                  <div key={i}>
                    <small className="cmp-mobile">{short(names[i])}</small>
                    {c ? (
                      <>
                        {c.value}
                        <button
                          className="cmp-source"
                          onClick={() => read(c.id)}
                        >
                          {c.method} · 第 {c.page} 页 ↗
                        </button>
                      </>
                    ) : (
                      <span className="cmp-missing">未定位 · 待核对</span>
                    )}
                  </div>
                ))}
              </div>
            ))}
            {only && !changed.length && <p>所有字段文字相同。</p>}
          </div>
          <small>
            仅比较提取文字，未定位不代表原文没有相关条款。点击页码核查证据。
          </small>
        </>
      )}
      {busy && (
        <p role="status">
          {steps.at(-1)?.label || "正在读取文档…"}　
          <button onClick={() => controller.current?.abort()}>停止</button>
        </p>
      )}
      {!!steps.length && (
        <details open={busy}>
          <summary>执行记录 · {steps.length} 步</summary>
          {steps.map((s, i) => (
            <p key={i}>
              {s.label} {s.chunks !== undefined && " · " + s.chunks + " 片段"}
              {s.selected !== undefined && " · 采纳 " + s.selected + " 句"}
              <span>{s.ms} ms</span>
            </p>
          ))}
        </details>
      )}
      {source && (
        <SourceReader cid={source} token={token} close={() => read("")} />
      )}
    </section>
  );
}
