import { chromium } from "playwright-core";
import assert from "node:assert/strict";
const origin = process.env.FOLIO_ORIGIN || "http://127.0.0.1:8080";
const browser = await chromium.launch({executablePath:process.env.BROWSER_EXE});
const page = await browser.newPage({viewport:{width:1440,height:960}});
const button = name => page.getByRole("button",{name}).first();
let headers;
try {
  await page.goto(origin);
  const guest = page.waitForResponse(r=>r.url().endsWith("/auth/guest"));
  await button(/免登录体验/).click();
  headers = {Authorization:"Bearer "+(await (await guest).json()).token};
  await page.locator(".doc").nth(3).waitFor();
  await button(/知识库管理/).click();
  await page.locator(".kb-file").nth(3).waitFor();
  await page.getByText(/每日 2 份/).waitFor();
  await page.screenshot({path:"docs/library.png",fullPage:true});
  await button("检索测试").click();
  await page.locator(".kb-lab textarea").fill("Folio 如何检索文档？");
  await button("运行检索").click();
  await page.locator(".kb-hit").first().getByText(/词项覆盖/).waitFor();
  await page.screenshot({path:"docs/lab.png",fullPage:true});
  console.log("PASS guest-only screenshots, upload limit and rerank labels");
} finally {
  if(headers)assert.equal((await page.request.delete(origin+"/api/auth/guest",{headers})).status(),204);
  await browser.close();
}
