export type Auth = { guest?:boolean; username: string; token: string };
export type Lib = { id: string; name: string };
export type Doc = Lib & { state: string; count: number; error: string | null };
export type Thread = { id: string; title: string };
export type Ref = {
  channels?:string[];
  id: string;
  source: string;
  chunk: number;
  page: number;
  text: string;
  score: number;
};
export type Trace = {
  tool_name: string;
  arguments: Record<string, string>;
  result: Record<string, number> | null;
  elapsed_ms: number | null;
  error: string | null;
};
export type Turn = {
  id: string;
  question: string;
  answer: string;
  refs: Ref[];
  steps?: { stage:string; detail:string; ms:number; degraded:boolean }[];
  trace: Trace | null;
  mode: string;
  state: string;
};
const base = (process.env.NEXT_PUBLIC_API_BASE_URL || "/api").replace(
  /\/$/,
  "",
);
export async function request(
  path: string,
  token: string,
  opts: RequestInit = {},
) {
  const headers = new Headers(opts.headers);
  if (token) headers.set("Authorization", "Bearer " + token);
  if (typeof opts.body === "string")
    headers.set("Content-Type", "application/json");
  const r = await fetch(base + path, { ...opts, headers, cache: "no-store" });
  if (!r.ok) {
    const j = await r.json().catch(() => null);
    if (r.status === 401 && token) window.dispatchEvent(new Event("expired"));
    throw Error(j?.error?.message || "请求失败：" + r.status);
  }
  return r;
}
export async function api<T>(
  path: string,
  token: string,
  opts: RequestInit = {},
): Promise<T> {
  const r = await request(path, token, opts);
  return await r.json();
}
export async function consume(
  r: Response,
  onEvent: (e: string, d: any) => void,
) {
  if (!r.body) throw Error("浏览器无法读取事件流。");
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "",
    done = false;
  try {
    while (true) {
      const x = await reader.read();
      if (x.done) break;
      buf += x.value;
      let m;
      while ((m = /\r?\n\r?\n/.exec(buf))) {
        const block = buf.slice(0, m.index);
        buf = buf.slice(m.index + m[0].length);
        const lines = block.split(/\r?\n/),
          event = lines
            .find((l) => l.startsWith("event:"))
            ?.slice(6)
            .trim();
        const data = lines
          .filter((l) => l.startsWith("data:"))
          .map((l) => l.slice(5).trimStart())
          .join("\n");
        if (event && data) {
          onEvent(event, JSON.parse(data));
          if (event === "done") done = true;
        }
      }
    }
    if (!done) throw Error("连接中断，可从会话历史查看已保存内容。");
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
