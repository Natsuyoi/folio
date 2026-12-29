"use client";
import { useState } from "react";
import rows from "../../lib/benchmark.json";
import "./eval.css";

const methods = {
  guard: "标识符校验",
  "v1.3": "V1.3 重排",
  rrf: "RRF 融合",
  bm25: "BM25",
  hash: "哈希向量",
};
type Key = keyof typeof methods;
const keys = Object.keys(methods) as Key[];
const known = rows.filter((r) => r.gold);
const missing = rows.filter((r) => !r.gold);
function metrics(k: Key) {
  const ranks = known.map((r) => r.top4[k].indexOf(r.gold!) + 1);
  return [
    ranks.filter((i) => i === 1).length / known.length,
    ranks.filter(Boolean).length / known.length,
    ranks.reduce((n, i) => (i ? n + 1 / i : n), 0) / known.length,
    missing.filter((r) => !r.top4[k].length).length / missing.length,
  ];
}
const labels = ["首位命中", "前四命中", "MRR@4", "正确空返"];
const format = (x: number, i: number) =>
  i === 2 ? x.toFixed(3) : (x * 100).toFixed(1) + "%";
export default function Evaluation() {
  const [metric, setMetric] = useState(0),
    [key, setKey] = useState<Key>("guard"),
    [miss, setMiss] = useState(true);
  const cases = (metric === 3 ? missing : known)
    .map((r) => {
      const hits = r.top4[key],
        rank = r.gold ? hits.indexOf(r.gold) + 1 : 0;
      const pass = r.gold
        ? metric === 0
          ? rank === 1
          : rank > 0
        : !hits.length;
      return { ...r, hits, rank, pass };
    })
    .filter((r) => !miss || !r.pass);
  return (
    <main className="eval-page">
      <a href="/">←　Folio 工作台</a>
      <h1>检索评估</h1>
      <p>
        离线快照 · {known.length} 道有答案题 / {missing.length} 道无答案题 ·
        不评估生成质量
      </p>
      <div className="eval-tabs">
        {metrics(key).map((x, i) => (
          <button
            key={i}
            aria-pressed={metric === i}
            onClick={() => setMetric(i)}
          >
            {labels[i]}
            <strong>{format(x, i)}</strong>
          </button>
        ))}
      </div>
      <section>
        <h2>{labels[metric]} · 策略对比</h2>
        <p>
          {
            [
              "正确文档排在第一位的比例",
              "前四位包含正确文档的比例",
              "前四位中正确文档排名倒数的均值，未命中记 0",
              "无答案时未返回任何文档的比例",
            ][metric]
          }
        </p>
        {keys.map((k) => {
          const x = metrics(k)[metric];
          return (
            <button
              key={k}
              className="eval-bar"
              aria-pressed={key === k}
              onClick={() => setKey(k)}
            >
              {methods[k]}
              <span>
                <i style={{ width: x * 100 + "%" }} />
              </span>
              <b>{format(x, metric)}</b>
            </button>
          );
        })}
      </section>
      <section>
        <div className="eval-head">
          <h2>
            {methods[key]} · {cases.length} 题
          </h2>
          <label>
            <input
              type="checkbox"
              checked={miss}
              onChange={(e) => setMiss(e.target.checked)}
            />{" "}
            只看未命中
          </label>
        </div>
        {!cases.length && <p>此项全部命中</p>}
        {cases.map((r) => (
          <details key={r.query}>
            <summary>
              {r.query}
              <small>
                {r.rank
                  ? "第 " + r.rank + " 位"
                  : r.hits.length
                    ? r.gold
                      ? "未命中"
                      : "误召回"
                    : "空返"}
              </small>
            </summary>
            <p>预期：{r.gold || "不返回文档"}</p>
            <p>召回：{r.hits.join(" → ") || "无"}</p>
          </details>
        ))}
      </section>
    </main>
  );
}
