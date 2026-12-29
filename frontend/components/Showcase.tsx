import Brand from "./Brand";
import { useState } from "react";

const examples = [
  [
    "产品设计",
    "Folio 如何检索文档？",
    "Folio 同时检索关键词和语义相似的片段，合并两路排名，再从候选片段中挑选证据。",
    "Folio 技术手册.md",
    "系统将问题向量与当前知识库分块比较，按余弦相似度召回；同时用 BM25 检索关键词。",
  ],
  [
    "技术面试",
    "B+ 树为什么适合范围查询？",
    "找到第一个合适的叶子节点后，就可以沿链表扫描后续记录，无需逐条从根节点查找。",
    "工程笔记 · 索引.md",
    "叶子节点通过链表相连，适合范围扫描。",
  ],
  [
    "企业制度",
    "入职三年可以休几天年假？",
    "根据示例制度，满三年可以享受十天带薪年假，申请需要提前三个工作日提交。",
    "员工手册 · 示例.md",
    "满三年享有十天带薪年假。年假申请需提前三个工作日提交。",
  ],
];

function Atlas() {
  return (
    <svg className="atlas" viewBox="0 0 600 520" fill="none" aria-hidden="true">
      <defs>
        <radialGradient id="halo">
          <stop stopColor="#8266ff" stopOpacity=".55" />
          <stop offset="1" stopColor="#abb3ff" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="leaf">
          <stop stopColor="#30239d" />
          <stop offset=".5" stopColor="#7265ff" />
          <stop offset="1" stopColor="#bdb7ff" />
        </linearGradient>
        <linearGradient id="glass" x2="0" y2="1">
          <stop stopColor="#fff" />
          <stop offset="1" stopColor="#d9d9ff" />
        </linearGradient>
        <path
          id="diamond"
          d="M300 81 Q311 81 322 87 L483 169 Q504 180 483 191 L322 274 Q300 285 278 274 L117 191 Q96 180 117 169 L278 87 Q289 81 300 81Z"
        />
        <path
          id="spark"
          d="M0 -26 Q3 -4 23 0 Q3 4 0 26 Q-3 4 -23 0 Q-3 -4 0 -26"
        />
      </defs>
      <ellipse cx="300" cy="287" rx="300" ry="230" fill="url(#halo)" />
      <g transform="rotate(-24 300 264)" stroke="#9890ea" strokeWidth=".8">
        {[0, 1, 2, 3].map((i) => (
          <ellipse
            key={i}
            cx="300"
            cy="264"
            rx={291 + i * 7}
            ry={132 + i * 9}
            opacity={1 - i * 0.22}
            strokeDasharray={i === 0 ? "4 6" : ""}
          />
        ))}
      </g>
      {[150, 98, 46, 0].map((y, i) => (
        <g key={i} transform={"translate(0 " + y + ")"}>
          <use href="#diamond" y="9" fill={i === 3 ? "#9584ff" : "#4736be"} />
          <use href="#diamond" y="4" stroke="#fff" opacity=".45" />
          <use
            href="#diamond"
            fill={i === 3 ? "url(#glass)" : "url(#leaf)"}
            stroke="#ffffff"
            strokeWidth="1.6"
          />
          {i !== 3 && (
            <path
              d="M138 179L300 263L462 179"
              stroke="#e9e3ff"
              strokeWidth="2"
            />
          )}
        </g>
      ))}
      <g transform="translate(300 179) scale(1.22 .78)" fill="url(#leaf)">
        <use href="#spark" transform="scale(2.65)" />
        <use href="#spark" x="54" y="-47" />
      </g>
      {[
        [83, 154, 0.8],
        [478, 355, 1],
        [392, 54, 0.48],
        [115, 378, 0.4],
        [545, 94, 0.45],
      ].map(([x, y, s]) => (
        <use
          key={x}
          href="#spark"
          fill="#6653df"
          transform={"translate(" + x + " " + y + ") scale(" + s + ")"}
        />
      ))}
      <g fill="#6048dc" stroke="#fff" strokeWidth="3">
        <circle cx="117" cy="440" r="7" />
        <circle cx="539" cy="111" r="7" />
      </g>
    </svg>
  );
}
export default function Showcase({
  enter,
  login,
  waiting,
  error,
}: {
  enter: () => void;
  login: () => void;
  waiting: boolean;
  error: string;
}) {
  const [tab, pick] = useState(0);
  const [, question, answer, doc, excerpt] = examples[tab];
  const repo = process.env.NEXT_PUBLIC_REPO_URL;
  const cta = (
    <button onClick={enter} disabled={waiting} className="launch">
      {waiting ? "正在创建体验空间…" : "免登录体验　↗"}
    </button>
  );
  return (
    <main className="show">
      <nav>
        <Brand />
        <div>
          <a href="#demo">示例问答</a>
          <a href="/evaluation/">检索评估</a>
          <a href="/api/docs">API 文档 ↗</a>
          {repo?.startsWith("https://github.com/") && (
            <a href={repo}>GitHub ↗</a>
          )}
        </div>
        {process.env.NEXT_PUBLIC_DEMO === "true" ? (
          cta
        ) : (
          <button onClick={login}>登录 / 注册</button>
        )}
      </nav>
      <section className="sky">
        <div className="hero13">
          <div>
            <small>
              <i /> Folio 1.3　/　AI 知识工作台
            </small>
            <h1>
              读懂文档，
              <br />
              <em>让回答有出处。</em>
            </h1>
            <p>
              上传资料，用自然语言提问。Folio
              从你的知识库中检索答案，带你回到原文，逐条核对依据。
            </p>
            <div>
              {cta}
              <a href="#demo">查看示例　↓</a>
            </div>
            {error ? (
              <p role="alert">{error}</p>
            ) : (
              <aside>
                独立访客空间 · 内置 9 份资料 ·{" "}
                {process.env.NEXT_PUBLIC_DEMO === "true"
                  ? "休眠后重置"
                  : "8 小时后过期"}
              </aside>
            )}
          </div>
          <Atlas />
        </div>
      </section>
      <section id="demo">
        <div className="demoTop">
          <div>
            <small>01　/　互动示例</small>
            <h2>从回答，回到原文</h2>
          </div>
          <div>
            {examples.map(([label], i) => (
              <button aria-pressed={tab === i} key={i} onClick={() => pick(i)}>
                {label}
              </button>
            ))}
          </div>
        </div>
        <div className="sample13">
          <div>
            <b>{question}</b>
            <h3>✦　Folio Agent</h3>
            {answer} <a href="#excerpt">[1]</a>
          </div>
          <div id="excerpt">
            <small>来源 01 　/　原文摘录</small>
            <h3>{doc}</h3>「{excerpt}」
          </div>
        </div>
      </section>
      <section id="pipeline">
        <small>02　/　工作原理</small>
        <h2>知识库如何工作？</h2>
        <div>
          {[
            [
              "01",
              "解析与索引",
              "批量导入 PDF、Markdown 和文本，按页切分，建立向量和全文索引。",
            ],
            [
              "02",
              "混合检索",
              "结合语义相似度和关键词匹配，融合排名、去除重复片段。",
            ],
            [
              "03",
              "回答与验证",
              "查看流式回答、引用原文和只读工具的真实参数、耗时与结果。",
            ],
          ].map(([n, t, s]) => (
            <article key={n}>
              <small> / {n}</small>
              <h3>{t}</h3>
              {s}
            </article>
          ))}
        </div>
      </section>
      <footer>
        <Brand />
        {cta}
      </footer>
    </main>
  );
}
