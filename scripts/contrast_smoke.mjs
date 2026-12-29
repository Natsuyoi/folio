import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const browser=await chromium.launch({executablePath:process.env.BROWSER_EXE});
const origin=process.env.FOLIO_ORIGIN || "http://127.0.0.1:18144";
const p=await browser.newPage({viewport:{width:1366,height:980}});
const button=name=>p.getByRole("button",{name}).first();
let headers;
try {
  await p.goto(origin);
  const guest=p.waitForResponse(r=>r.url().endsWith("/auth/guest"));
  await button(/免登录体验/).click();
  headers={Authorization:"Bearer "+(await (await guest).json()).token};
  await p.locator(".doc").nth(5).waitFor();
  await button(/知识库管理/).click();
  await button("检索测试").click();
  await button(/SYNC-401/).click();
  await p.locator(".kb-hit").first().getByText(/刷新令牌/).waitFor();
  assert.equal(await p.locator(".kb-hit").count(),1);
  console.log(await p.locator(".lab-ab").innerText());
  await button(/SYNC-402/).click();
  await p.locator(".lab-ab [role=status]").waitFor();
  assert.equal(await p.locator(".kb-hit").count(),0);
  assert.ok(await p.locator(".lab-ab section").first().locator("button").count()>0);
  console.log(await p.locator(".lab-ab").innerText());
  if(process.env.SHOT) await p.screenshot({path:process.env.SHOT,fullPage:true});
  await p.setViewportSize({width:390,height:844});
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  console.log("PASS exact match, absent code, mobile layout");
} finally {
  if(headers)await p.request.delete(origin+"/api/auth/guest",{headers});
  await browser.close();
}
