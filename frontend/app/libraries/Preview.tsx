import { useEffect, useState } from "react";
import { api, request } from "../../lib/api";
import type { FileRow } from "./Files";
type Part = { seq: number; page: number; text: string; id: string };
export default function Preview({
  doc,
  close,
  token,
}: {
  doc: FileRow;
  close: () => void;
  token: string;
}) {
  const [offset, page] = useState(0),
    [rows, set] = useState<Part[]>([]),
    [error, fail] = useState("");
  const path = "/documents/" + doc.id;
  useEffect(() => {
    let live = true;
    set([]);
    api<{ chunks: Part[] }>(path + "/preview?offset=" + offset, token)
      .then((r) => {
        if (live) set(r.chunks);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [offset, path, token]);
  async function download() {
    try {
      const r = await request(path + "/original", token);
      const a = document.createElement("a");
      a.download = doc.name;
      a.href = URL.createObjectURL(await r.blob());
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    } catch (e) {
      fail((e as Error).message);
    }
  }
  return (
    <div
      className="overlay"
      onKeyDown={(e) => {
        if (e.key === "Escape") close();
      }}
    >
      <section
        role="dialog"
        aria-modal
        aria-label="文档预览"
        className="kb-preview"
      >
        <div className="kb-row">
          <span className="eyebrow">DOCUMENT / 文档预览</span>
          <button autoFocus onClick={close}>
            关闭 ×
          </button>
        </div>
        <h2>{doc.name}</h2>
        <div className="kb-row">
          <small>
            {doc.count} 个片段 · {new Date(doc.created).toLocaleString()}
          </small>
          {doc.original ? (
            <button className="sourcebtn" onClick={download}>
              下载原文件
            </button>
          ) : (
            <small>仅有历史解析文本</small>
          )}
        </div>
        {error && <p className="alert">{error}</p>}
        <div key={offset} className="kb-text">
          {rows.map((c) => (
            <article key={c.id}>
              <small>
                第 {c.page} 页　/　片段 {c.seq}
              </small>
              <p>{c.text}</p>
            </article>
          ))}
        </div>
        <div className="kb-row">
          <button disabled={!offset} onClick={() => page(offset - 10)}>
            上一组
          </button>
          <small>
            {offset + 1}–{offset + rows.length} / {doc.count}
          </small>
          <button
            disabled={offset + 10 >= doc.count}
            onClick={() => page(offset + 10)}
          >
            下一组
          </button>
        </div>
      </section>
    </div>
  );
}
