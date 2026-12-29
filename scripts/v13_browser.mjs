import { chromium } from "playwright-core";
import { mkdir } from "node:fs/promises";
import assert from "node:assert/strict";
const root = process.env.FOLIO_ORIGIN || "http://127.0.0.1:8080";
const dir = "verification/v13/";
await mkdir(dir, { recursive: true });
const b = await chromium.launch({ executablePath: process.env.BROWSER_EXE });
const p = await b.newPage({ viewport: { width: 1440, height: 960 } });
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
const btn = (name) => p.getByRole("button", { name, exact: true }).first();
const shot = (name) => p.screenshot({ path: dir + name + ".png" });
let headers;
try {
  const home = await p.goto(root);
  assert.match(home.headers().server, /nginx/);
  await btn("免登录体验　↗").waitFor();
  await shot("home");
  await btn("技术面试").click();
  await p.getByText(/找到第一个/).waitFor();
  await p.setViewportSize({ width: 390, height: 844 });
  assert.ok(
    await p.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  );
  await p.locator("nav .brand").waitFor();
  await shot("mobile-home");
  const g = p.waitForResponse((r) => r.url().endsWith("/auth/guest"));
  await btn("免登录体验　↗").click();
  const guest = await (await g).json();
  assert.ok(guest.guest);
  headers = { Authorization: "Bearer " + guest.token };
  const api = async (path) =>
    (await p.request.get(root + "/api/" + path, { headers })).json();
  console.log("PASS landing and guest", await api("runtime"));
  await p.locator(".doc").nth(3).waitFor();
  assert.ok(
    await p.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
  );
  await p.setViewportSize({ width: 1440, height: 960 });
  await shot("desk");
  const lib = (await api("libraries"))[0];
  const stream = p.waitForResponse((r) => r.url().endsWith("/stream"), {
    timeout: 120000,
  });
  await btn("Folio 如何检索文档？ ↗").click();
  const res = await stream;
  const body = await res.text();
  console.log(
    "HTTP",
    res.status(),
    "events",
    body.match(/event: (?!delta)\w+/g),
    "deltas",
    body.match(/event: delta/g)?.length,
  );
  assert.match(body, /event: done/);
  const t = (await api("libraries/" + lib.id + "/threads"))[0];
  const a = (await api("threads/" + t.id + "/turns"))[0];
  console.log(
    a.mode,
    a.state,
    a.trace?.tool_name,
    a.trace?.error,
    a.refs.map((x) => x.source),
  );
  assert.equal(a.mode, "model");
  assert.equal(a.state, "complete");
  assert.ok(a.refs.length);
  assert.match(a.answer, /\[1\]/);
  await p.reload();
  await p.getByText("模型回答", { exact: true }).waitFor();
  await shot("answer");
  await btn("查看原文 ↗").click();
  await p.locator(".reader .hit").waitFor();
  assert.deepEqual(errors, []);
  console.log("PASS Nginx SSE, model, replay, evidence");
} finally {
  if (headers)
    console.log(
      "guest cleanup",
      (await p.request.delete(root + "/api/auth/guest", { headers })).status(),
    );
  await b.close();
}
