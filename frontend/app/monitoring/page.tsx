"use client";

import { FormEvent, useEffect, useState } from "react";
import { api, Auth } from "../../lib/api";

type Latency = { samples: number; mean_ms: number | null; p50_ms: number | null; p95_ms: number | null };
type Summary = {
  total_events: number; model_calls: number; tool_calls: number; errors: number; fallbacks: number;
  usage: Record<string, { total: number | null; samples: number }>;
  latency: Latency; model_latency: Latency; tool_latency: Latency;
  tool_success: { successes: number; samples: number; rate: number | null };
  retrieval: { events: number; samples: number; hits: number; hit_rate: number | null };
};
type Run = { trace_id: string; created: string; status: string; duration_ms: number | null };
type Event = { id: string; created: string; kind: string; model: string | null; tool: string | null; duration_ms: number | null; status: string; data: Record<string, unknown> };
type Trace = { trace_id: string; events: Event[]; truncated: boolean; limit: number; scope: string };
const display = (v: number | null | undefined, suffix = "") => v == null ? "暂无数据" : `${Number(v.toFixed(2)).toLocaleString()}${suffix}`;
const rate = (v: number | null) => v == null ? "暂无数据" : `${(v * 100).toFixed(1)}%`;
const date = (v: string) => { const d = new Date(v); return isNaN(d.valueOf()) ? v : d.toLocaleString(); };

export default function Monitoring() {
  const [token, setToken] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [trace, setTrace] = useState<Trace | null>(null);
  const [traceId, setTraceId] = useState("");
  const [error, setError] = useState("");
  const [runError, setRunError] = useState("");
  const [runsLoading, setRunsLoading] = useState(true);
  const [traceError, setTraceError] = useState("");
  const [loading, setLoading] = useState(false);
  const [traceLoading, setTraceLoading] = useState(false);
  const [dark, setDark] = useState(false);
  useEffect(() => {
    try { const auth: Auth = JSON.parse(sessionStorage.getItem("folio") || "null"); setToken(auth?.token || null); } catch { setToken(null); }
    const enabled = localStorage.getItem("folio-theme") === "dark";
    setDark(enabled); document.documentElement.dataset.theme = enabled ? "dark" : "light";
    setReady(true);
  }, []);
  useEffect(() => {
    if (!token) return;
    api<{ runs: Run[] }>("/monitoring/runs", token).then(x => setRuns(x.runs)).catch(e => setRunError(e instanceof Error ? e.message : "运行列表加载失败")).finally(() => setRunsLoading(false));
  }, [token]);
  async function loadSummary(query = "") {
    if (!token) return;
    setLoading(true); setError(""); setSummary(null);
    try { setSummary(await api<Summary>("/monitoring" + query, token)); }
    catch (e) { setError(e instanceof Error ? e.message : "监控数据加载失败"); }
    finally { setLoading(false); }
  }
  useEffect(() => { if (token) void loadSummary(); }, [token]);
  async function loadTrace(id: string) {
    if (!token || !id.trim()) return;
    setTraceId(id.trim()); setTrace(null); setTraceError(""); setTraceLoading(true);
    try { setTrace(await api<Trace>("/monitoring/traces/" + encodeURIComponent(id.trim()), token)); }
    catch (e) { setTraceError(e instanceof Error ? e.message : "轨迹加载失败"); }
    finally { setTraceLoading(false); }
  }
  function filter(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget), p = new URLSearchParams();
    for (const key of ["start", "end", "model", "tool"]) {
      const value = String(f.get(key) || "").trim();
      if (value) p.set(key, key === "start" || key === "end" ? new Date(value).toISOString() : value);
    }
    void loadSummary(p.size ? "?" + p : "");
  }
  function toggleTheme() {
    const next = !dark; setDark(next); localStorage.setItem("folio-theme", next ? "dark" : "light");
    document.documentElement.dataset.theme = next ? "dark" : "light";
  }
  return <main className="monitor">
    <header className="monitor-header"><div><a href="/">← 返回工作台</a><div className="eyebrow">FOLIO / OBSERVABILITY</div><h1>运行监控<span>.</span></h1><p>当前登录用户的真实运行事件与聚合统计</p></div><button className="theme-toggle" aria-pressed={dark} onClick={toggleTheme}>{dark ? "☀ 切换浅色" : "☾ 切换深色"}</button></header>
    {!ready ? <p>正在读取登录状态…</p> : !token ? <p role="alert" className="alert">缺少登录 token。请先<a href="/?login">登录工作台</a>后查看监控。</p> : <>
      <form onSubmit={filter} className="monitor-filters">
        <label>开始时间（本地）<input name="start" type="datetime-local" /></label>
        <label>结束时间（本地）<input name="end" type="datetime-local" /></label>
        <label>模型（精确匹配）<input name="model" maxLength={100} placeholder="全部模型" /></label>
        <label>工具（精确匹配）<input name="tool" maxLength={100} placeholder="全部工具" /></label>
        <button className="primary" disabled={loading}>筛选</button>
      </form>
      <p className="muted">筛选条件同时生效，时间边界包含端点；轨迹详情按 ID 单独查询，不受筛选限制。</p>
      {loading && <p role="status">正在加载统计…</p>}{error && <p role="alert" className="alert">{error}</p>}
      {summary && <>
        {summary.total_events === 0 && <p className="monitor-empty">当前筛选范围没有事件。</p>}
        <div className="metrics">
          <div className="metric"><small>事件 / 模型 / 工具</small><b>{summary.total_events}</b><small>{summary.model_calls} 次模型 · {summary.tool_calls} 次工具</small></div>
          <div className="metric"><small>总 Token</small><b>{display(summary.usage.total_tokens?.total)}</b><small>有数据的模型调用 {summary.usage.total_tokens?.samples ?? 0} 次</small></div>
          <div className="metric"><small>事件平均延迟</small><b>{display(summary.latency.mean_ms, " ms")}</b><small>P95 {display(summary.latency.p95_ms, " ms")} · 样本 {summary.latency.samples}</small></div>
          <div className="metric"><small>工具成功率</small><b>{rate(summary.tool_success.rate)}</b><small>{summary.tool_success.successes} / {summary.tool_success.samples} 次</small></div>
          <div className="metric"><small>检索命中率</small><b>{rate(summary.retrieval.hit_rate)}</b><small>已知命中 {summary.retrieval.hits} / {summary.retrieval.samples} · 检索 {summary.retrieval.events} 次</small></div>
          <div className="metric"><small>错误 / 降级事件</small><b>{summary.errors} / {summary.fallbacks}</b><small>按事件计数，并非运行次数</small></div>
          <div className="metric"><small>输入 / 输出 Token</small><b>{display(summary.usage.prompt_tokens?.total)} / {display(summary.usage.completion_tokens?.total)}</b><small>分别有数据 {summary.usage.prompt_tokens?.samples ?? 0} / {summary.usage.completion_tokens?.samples ?? 0} 次</small></div>
          <div className="metric"><small>模型 / 工具平均延迟</small><b>{display(summary.model_latency.mean_ms)} / {display(summary.tool_latency.mean_ms)}</b><small>ms · 样本 {summary.model_latency.samples} / {summary.tool_latency.samples}</small></div>
        </div>
        <p className="muted">Token 仅汇总实际返回的用量；缺失不估算。延迟仅计有记录的样本；检索命中率不将未知计为未命中。</p>
      </>}
      <section className="monitor-section"><h2>最近运行</h2><p className="muted">最近的运行事件；此列表不受上方筛选影响。</p>
        {runsLoading ? <p role="status">正在加载运行记录…</p> : runError ? <p role="alert" className="alert">{runError}</p> : !runs.length ? <p className="monitor-empty">暂无运行记录。</p> : <div className="monitor-table"><table><thead><tr><th>时间</th><th>轨迹 ID</th><th>状态</th><th>耗时</th><th></th></tr></thead><tbody>{runs.map((run, i) => <tr key={run.trace_id + i}><td>{date(run.created)}</td><td><code>{run.trace_id}</code></td><td>{run.status}</td><td>{display(run.duration_ms, " ms")}</td><td><button onClick={() => void loadTrace(run.trace_id)}>查看轨迹 →</button></td></tr>)}</tbody></table></div>}
      </section>
      <section className="monitor-section"><h2>执行轨迹</h2><form onSubmit={e => { e.preventDefault(); void loadTrace(traceId); }}><label>轨迹 ID<input value={traceId} onChange={e => setTraceId(e.target.value)} placeholder="输入轨迹 ID" /></label><button className="primary" disabled={!traceId.trim() || traceLoading}>查询</button></form>
        {traceLoading && <p role="status">正在加载轨迹…</p>}{traceError && <p role="alert" className="alert">{traceError}</p>}
        {trace && <><p className="muted">{trace.trace_id} · {trace.events.length} 条事件{trace.truncated ? ` · 仅展示前 ${trace.limit} 条` : ""}。监控事件不保存请求或模型内容。</p>{trace.events.length ? <ol className="trace-list">{trace.events.map(event => <li key={event.id}><div><strong>{event.kind}</strong> · {event.status} <small>{date(event.created)} · {display(event.duration_ms, " ms")}</small></div><p>模型：{event.model || "未提供"}　工具：{event.tool || "未提供"}</p><details><summary>事件数据</summary><pre>{JSON.stringify(event.data, null, 2)}</pre></details></li>)}</ol> : <p className="monitor-empty">该轨迹没有事件。</p>}</>}
      </section>
    </>}
  </main>;
}
