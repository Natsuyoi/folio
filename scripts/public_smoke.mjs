import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const url=process.env.FOLIO_ORIGIN || "http://127.0.0.1:18313";
const b=await chromium.launch({executablePath:process.env.BROWSER_EXE});
const p=await b.newPage({viewport:{width:390,height:844}});
const btn=name=>p.getByRole("button",{name}).first();
let headers;
try {
  await p.goto(url+"/evaluation/");
  await p.locator(".eval-tabs").waitFor();
  assert.equal(await p.locator(".eval-bar").count(),5);
  await btn(/正确空返/).click();
  assert.equal(await p.locator(".eval-page details").count(),2);
  await btn(/V1.3 重排/).click();
  assert.equal(await p.locator(".eval-page details").count(),8);
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await p.setViewportSize({width:1280,height:930});
  await btn(/标识符校验/).click();
  await btn(/首位命中/).click();
  await p.locator("summary").first().click();
  if(process.env.REPORT_SHOT) await p.screenshot({path:process.env.REPORT_SHOT,fullPage:true});
  console.log("PASS evaluation and 390px layout");
  await p.goto(url);
  const guest=p.waitForResponse(r=>r.url().endsWith("/auth/guest"));
  await btn(/免登录体验/).click();
  headers={Authorization:"Bearer "+(await (await guest).json()).token};
  await p.locator(".doc").nth(8).waitFor();
  assert.equal(await p.getByText("＋ 上传文档").count(),0);
  console.log("PASS guest and 9 docs");
  const stream=p.waitForResponse(r=>r.url().endsWith("/stream"));
  await btn(/Folio 如何检索文档/).click();
  const body=await (await stream).text();
  console.log("SSE deltas",body.match(/event: delta/g)?.length,"model",body.includes('"mode": "model"'));
  assert.match(body,/event: done/);
  assert.match(body,/"mode": "model"/);
  assert.match(body,/event: step/);
  await p.reload();
  await p.getByText("模型回答",{exact:true}).waitFor();
  await p.getByText(/执行链路/).first().click();
  await p.locator(".run-step").nth(2).waitFor();
  console.log("PASS saved stages",await p.locator(".run-step").allTextContents());
  await p.setViewportSize({width:390,height:844});
  await btn(/知识库管理/).click();
  await p.locator(".kb-file").nth(8).waitFor();
  const lib=new URL(p.url()).searchParams.get("library");
  assert.ok(lib);
  for(const path of ["auth/register","libraries/"+lib+"/documents"]){
    assert.equal((await p.request.post(url+"/api/"+path,{headers,data:{}})).status(),403);
  }
  await btn("检索测试").click();
  await p.locator(".kb-lab textarea").fill("Folio 如何检索文档？");
  await btn("运行检索").click();
  await p.locator(".kb-hit").first().waitFor();
  console.log("PASS reload, demo restrictions, lab");
} finally {
  try {
    if(headers){
      const res=await p.request.delete(url+"/api/auth/guest",{headers});
      assert.equal(res.status(),204,"guest cleanup");
      console.log("PASS guest cleanup",res.status());
    }
  } finally { await b.close(); }
}
