import { Doc, Turn } from "../lib/api";
export default function Evidence({
  turn,
  guest,
  docs,
  read,
  upload,
  busy,
}: {
  turn?: Turn;
  guest?: boolean;
  docs: Doc[];
  read: (id: string) => void;
  upload: () => void;
  busy: boolean;
}) {
  const trace = turn?.trace,
    refs = turn?.refs || [];
  return (
    <aside className="evidence">
      <div className="eyebrow">INSPECTOR</div>
      <h2>依据与工具</h2>
      {!!turn?.steps?.length && (
        <section>
          <details open={turn.state === "running"}>
            <summary>
              执行链路 · {turn.steps.length} 步 ·{" "}
              {Math.round(turn.steps.reduce((n, s) => n + s.ms, 0))} ms
            </summary>
            {turn.steps.map((s, index) => {
              const tool = (s as typeof s & { tool?: { tool_name: string; arguments?: unknown; status?: string; result?: unknown; error?: string | null } }).tool;
              return <div key={s.stage + index} className="run-step">
                <b>{s.stage}</b>
                <span>{s.detail} · {s.degraded ? "降级 / 失败" : "完成"} · {s.ms} ms</span>
                {tool && <div className="step-tool">
                  <strong>{tool.tool_name} · {tool.status || "状态未提供"}</strong>
                  <div>输入</div><code>{tool.arguments == null ? "未提供" : JSON.stringify(tool.arguments, null, 2)}</code>
                  <div>{tool.error ? "错误" : "输出"}</div><code>{tool.error || (tool.result == null ? "未提供" : JSON.stringify(tool.result, null, 2))}</code>
                </div>}
              </div>;
            })}
          </details>
        </section>
      )}
      <section>
        <h3>
          来源引用 <i>{String(refs.length).padStart(2, "0")}</i>
        </h3>
        {refs.length ? (
          refs.map((r, i) => (
            <details key={r.id + "-" + i} open={i === 0}>
              <summary>
                <b className="refnum">{i + 1}</b> {r.source}
              </summary>
              <small>
                第 {r.page} 页 · 片段 {r.chunk} ·{" "}
                {r.channels?.includes("extractive") ? "原句抽取" : r.channels?.includes("vector") || !r.channels
                  ? "余弦 " + (r.score || 0).toFixed(2)
                  : "关键词命中"}
                {r.channels ? " · " + r.channels.join(" + ") : ""}
              </small>
              <p>{r.text}</p>
              <button className="sourcebtn" onClick={() => read(r.id)}>
                查看原文 ↗
              </button>
            </details>
          ))
        ) : (
          <p className="muted">回答引用的原文将在这里显示。</p>
        )}
      </section>
      <section>
        <h3>
          工具轨迹 <i>TRACE</i>
        </h3>
        {trace ? (
          <div className="tool">
            <b>↳ {trace.tool_name}</b>
            <small>
              {trace.elapsed_ms === null ? "运行中" : trace.elapsed_ms + " ms"}{" "}
              · {trace.error || (trace.result !== null ? "查询成功" : trace.elapsed_ms === null ? "等待结果" : "未返回结果")}
            </small>
            <div>ARGUMENTS</div>
            <code>{JSON.stringify(trace.arguments, null, 2)}</code>
            <div>{trace.error ? "ERROR" : "RESULT"}</div>
            <code>{trace.error || JSON.stringify(trace.result, null, 2)}</code>
          </div>
        ) : (
          <p className="muted">询问文档数量，或在提问前勾选统计工具。</p>
        )}
      </section>
      <section>
        <h3>
          知识库文档 <i>{String(docs.length).padStart(2, "0")}</i>
        </h3>
        {docs.map((d) => (
          <div className="doc" key={d.id}>
            <b>{d.name}</b>
            <small>
              {{
                ready: "已就绪",
                processing: "处理中",
                pending: "排队中",
                failed: "失败",
              }[d.state] || d.state}{" "}
              · {d.count} 个片段
            </small>
            {d.error && <small>{d.error}</small>}
          </div>
        ))}
        {process.env.NEXT_PUBLIC_DEMO === "true" ? (
          <small>演示资料只读 · 休眠后重置</small>
        ) : (
          <>
            <button disabled={busy} className="upload" onClick={upload}>
              ＋ 上传文档
            </button>
            <small>
              PDF / MD / TXT · {guest ? "单份 2 MiB · 每日 2 份" : "最大 4 MiB"}
            </small>
          </>
        )}
      </section>
    </aside>
  );
}
