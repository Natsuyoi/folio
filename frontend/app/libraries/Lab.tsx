import { useState, useEffect } from "react";
import { api, Ref } from "../../lib/api";
import SourceReader from "../../components/SourceReader";
type Hit = Ref & {
  fusion_rank?: number;
  rrf: number;
  rerank?: number;
  coverage?: number;
  vector_rank?: number;
  bm25_rank?: number;
  bm25?: number;
};
type Report = {
  comparison?: {
    codes: string[];
    missing: string[];
    before: Pick<Hit, "id" | "source" | "chunk">[];
  };
  results: Hit[];
  elapsed_ms: number;
  embedding_ms: number;
  context: string;
  model: string;
  warning: string | null;
  mode: string;
};
const modes: Record<string, string> = {
  hybrid: "混合检索",
  bm25: "关键词 BM25",
  vector: "语义向量",
};
export default function Lab({
  token,
  lid,
  guest,
}: {
  token: string;
  lid: string;
  guest?: boolean;
}) {
  const [q, write] = useState(""),
    [mode, choose] = useState("hybrid"),
    [k, top] = useState(4),
    [floor, threshold] = useState(0.52),
    [report, show] = useState<Report>(),
    [error, fail] = useState(""),
    [source, read] = useState(""),
    [busy, lock] = useState(false);
  useEffect(() => {
    api<{ k: number; floor: number }>("/runtime", token)
      .then((r) => {
        top(r.k);
        threshold(r.floor);
      })
      .catch((e) => fail(e.message));
  }, [token]);
  async function run(question = q, strategy = mode) {
    if (busy || !question.trim()) return;
    fail("");
    lock(true);
    show(undefined);
    try {
      show(
        await api<Report>("/libraries/" + lid + "/probe", token, {
          method: "POST",
          body: JSON.stringify({ question, k, mode: strategy, floor }),
        }),
      );
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <div className="kb-lab">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run();
        }}
        onChange={() => show(undefined)}
      >
        <div className="kb-row">
          <h2>测试问题</h2>
          <small>只检索，不调用对话模型，不写入会话</small>
        </div>
        {guest && (
          <div className="lab-examples">
            <span>试试相似故障码</span>
            {["SYNC-401", "SYNC-402"].map((code, i) => (
              <button
                key={code}
                type="button"
                disabled={busy}
                onClick={() => {
                  const example = code + " 同步失败怎么办？";
                  write(example);
                  choose("hybrid");
                  run(example, "hybrid");
                }}
              >
                {code} · {i ? "未收录" : "已有记录"} ↗
              </button>
            ))}
          </div>
        )}
        <textarea
          required
          disabled={busy}
          value={q}
          maxLength={3000}
          placeholder="输入想在本库查找的问题…"
          onChange={(e) => write(e.target.value)}
        />
        <div className="kb-row kb-options">
          <label>
            检索方式
            <select
              disabled={busy}
              value={mode}
              onChange={(e) => choose(e.target.value)}
            >
              {Object.entries(modes).map(([m, t]) => (
                <option key={m} value={m}>
                  {t}
                </option>
              ))}
            </select>
          </label>
          <label>
            Top-K
            <input
              type="number"
              required
              min={1}
              max={10}
              value={k || ""}
              disabled={busy}
              onChange={(e) => top(+e.target.value)}
            />
          </label>
          <label>
            最低余弦相似度
            <input
              type="number"
              required
              min="0"
              max="1"
              step=".01"
              disabled={busy || mode === "bm25"}
              value={floor}
              onChange={(e) => threshold(+e.target.value)}
            />
          </label>
          <button disabled={busy || !q.trim()} className="primary">
            {busy ? "检索中…" : "运行检索 →"}
          </button>
        </div>
      </form>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      {report ? (
        <>
          {report.warning && <p className="alert">{report.warning}</p>}
          {!!report.comparison?.codes.length && (
            <section className="lab-ab">
              <h3>
                完整编号校验 ·{" "}
                {report.comparison.codes.join(" / ").toUpperCase()}
              </h3>
              <div>
                {[report.comparison.before, report.results].map((rows, i) => (
                  <section key={i}>
                    <small>
                      {i ? "B　完整编号过滤 + 混合检索" : "A　原混合检索"}
                    </small>
                    {rows.map((r, j) => (
                      <button key={r.id} onClick={() => read(r.id)}>
                        <b>{j + 1}</b> {r.source} · #{r.chunk} ↗
                      </button>
                    ))}
                    {!rows.length && <p>无候选片段</p>}
                  </section>
                ))}
              </div>
              {report.comparison.missing.length > 0 && (
                <p role="status">
                  {report.comparison.codes.length > 8
                    ? "一次最多比较 8 个编号。"
                    : "当前 Top-K 未覆盖 " +
                      report.comparison.missing.join("、").toUpperCase() +
                      "，不向回答模型提供相似编号的片段。"}
                </p>
              )}
            </section>
          )}
          <div className="kb-row kb-results">
            <h2>命中 {report.results.length} 个片段</h2>
            <small>
              {modes[report.mode]} ·{" "}
              {report.mode !== "bm25"
                ? report.model + " · 嵌入 " + report.embedding_ms + " ms · "
                : ""}
              总计 {report.elapsed_ms} ms
            </small>
          </div>
          {!report.results.length ? (
            <p className="kb-empty">
              没有符合条件的片段。请调整问题、检索方式或相似度阈值。
            </p>
          ) : (
            <>
              {report.results.map((r, i) => (
                <article key={r.id} className="kb-hit">
                  <div className="kb-row">
                    <div>
                      <span className="refnum">{i + 1}</span> <b>{r.source}</b>
                      　
                      <small>
                        第 {r.page} 页 · 片段 {r.chunk}
                      </small>
                    </div>
                    <button className="sourcebtn" onClick={() => read(r.id)}>
                      查看原文 ↗
                    </button>
                  </div>
                  <p>{r.text}</p>
                  <div className="kb-scores">
                    {r.vector_rank && (
                      <span>
                        余弦 {r.score.toFixed(4)} · #{r.vector_rank}
                      </span>
                    )}
                    {r.bm25_rank && (
                      <span>
                        BM25 {r.bm25?.toPrecision(5)} · #{r.bm25_rank}
                      </span>
                    )}
                    {report.mode === "hybrid" && (
                      <span>
                        融合 #{r.fusion_rank} → 重排 #{i + 1} · RRF{" "}
                        {r.rrf.toFixed(6)} · 重排 {r.rerank?.toFixed(3)} ·
                        词项覆盖 {Math.round((r.coverage || 0) * 100)}%
                      </span>
                    )}
                  </div>
                </article>
              ))}
              <details className="kb-context">
                <summary>查看检索上下文 · {report.context.length} 字符</summary>
                <pre>{report.context}</pre>
              </details>
            </>
          )}
        </>
      ) : (
        !busy && (
          <p className="kb-empty">
            输入问题后，可比较关键词、向量和混合检索的排名与耗时。
          </p>
        )
      )}
      <small>
        混合检索按 RRF、词项覆盖和余弦综合重排，重排分越大越靠前；SQLite BM25
        越小越靠前。余弦阈值只影响向量通道。
      </small>
      {source && (
        <SourceReader cid={source} token={token} close={() => read("")} />
      )}
    </div>
  );
}
