import {chromium} from "playwright-core";
import {randomUUID} from "node:crypto";
import {readFile,mkdir} from "node:fs/promises";
import assert from "node:assert/strict";
const origin=process.env.FOLIO_ORIGIN||"http://127.0.0.1:8080";
const browser=await chromium.launch({executablePath:process.env.BROWSER_EXE});
const name="验收 · "+randomUUID().slice(0,8);
const path=(process.env.FOLIO_SCREENSHOTS||"verification/v12")+"/";
await mkdir(path,{recursive:true});
const p=await browser.newPage({viewport:{width:1440,height:980},acceptDownloads:true});
p.setDefaultTimeout(35000);
const button=(s,l=p)=>l.getByRole("button",{name:s,exact:true});
const row=n=>p.locator('.kb-file[data-name="'+n+'"]');
const state=(n,x)=>row(n).locator(".kb-state."+x).waitFor();
const fixture=(name,body)=>({name,mimeType:"text/plain",buffer:Buffer.from(body)});
const errors=[];
p.on("pageerror",e=>errors.push(e.message));
let created,headers;
try{
 const home=await p.goto(origin+'/?login');assert.match(home.headers().server,/nginx/);
 await p.getByLabel("用户名").fill("demo");
 await p.getByLabel("密码").fill(process.env.DEMO_PASSWORD);
 const login=p.waitForResponse(r=>r.url().endsWith("/api/auth/login"));
 await button("登录 →").click();headers={Authorization:"Bearer "+(await (await login).json()).token};
 await p.getByRole("button",{name:/知识库管理/}).click();
 await p.waitForURL("**/libraries?library=*");
 await button("＋ 新建知识库").click();
 await p.getByPlaceholder("知识库名称").fill(name);
 const creation=p.waitForResponse(r=>r.url().endsWith("/api/libraries")&&r.request().method()==="POST");
 await button("保存").click();
 created=(await (await creation).json()).id; assert.ok(created);
 await p.getByRole("heading",{name,exact:true}).waitFor();
 console.log("PASS Nginx sign-in, open management, create private library");
 const plain="出差报销需要提交电子发票，单次出差结束后十四天内提交。财务每周五统一付款。";
 const md="# 假期制度\n员工每年享有带薪年假十天，须提前三个工作日申请。";
 const pdf=await browser.newPage();await pdf.setContent("<p>Orchid cabin station 9139. Package pickup: noon to six.</p>");
 const buffer=await pdf.pdf();await pdf.close();
 await p.getByLabel("批量上传").setInputFiles([
   fixture("差旅政策.txt",plain),fixture("假期制度.md",md),fixture("已重命名.txt",plain),
   {name:"物流手册.pdf",mimeType:"application/pdf",buffer},fixture("错误样本.pdf","invalid pdf")]);
 await p.getByText("已跳过重复内容：差旅政策.txt").waitFor();
 for(const n of ["差旅政策.txt","假期制度.md","物流手册.pdf"])await state(n,"ready");
 await state("错误样本.pdf","failed");
 assert.equal(await p.locator(".kb-file").count(),4);
 console.log("PASS batch: 3 formats ready, renamed duplicate skipped, malformed PDF failed");
 await button("收起").click();
 await button("预览",row("物流手册.pdf")).click();
 await p.locator(".kb-text").getByText(/9139/).waitFor();
 const dl=p.waitForEvent("download");await button("下载原文件").click();
 assert.deepEqual(await readFile(await (await dl).path()),buffer);
 await button("关闭 ×").click();
 await button("重试",row("错误样本.pdf")).click();
 await row("错误样本.pdf").getByText(/第 2 次处理/).waitFor();
 await state("错误样本.pdf","failed");
 await p.getByLabel("换文件重试 错误样本.pdf").setInputFiles(fixture("会议室指南.md","会议室可提前七天预约，离开时请关闭投影仪。"));
 await state("会议室指南.md","ready");
 console.log("PASS PDF text preview, byte-identical download, failed job retry and corrected file");
 for(const [i,label] of ["重新解析","重新向量化"].entries()){
   await button(label,row("差旅政策.txt")).click();
   await row("差旅政策.txt").getByText(new RegExp("第 "+(i+2)+" 次处理")).waitFor();
   await state("差旅政策.txt","ready");
   await row("差旅政策.txt").getByText("向量 + 关键词").waitFor();
 }
 await p.getByPlaceholder("搜索文件名").fill("差旅");
 assert.equal(await p.locator(".kb-file").count(),1);
 await p.getByPlaceholder("搜索文件名").clear();
 await p.getByLabel("处理状态").selectOption("ready");
 assert.equal(await p.locator(".kb-file").count(),4);
 await p.reload();await state("差旅政策.txt","ready");
 await p.screenshot({path:path+"library.png",fullPage:true});
 console.log("PASS parse, re-embed, filter and reload");
 await button("检索测试").click();
 await p.locator(".kb-lab textarea").fill("出差报销需要提交什么？");
 await p.getByLabel("Top-K").fill("2");
 for(const mode of ["bm25","vector","hybrid"]){
  await p.getByLabel("检索方式").selectOption(mode);
  const result=p.waitForResponse(r=>r.url().endsWith("/probe"));
  await button("运行检索 →").click();
  const report=await (await result).json();
  assert.equal(report.mode,mode);assert.equal(report.results[0].source,"差旅政策.txt");
  assert.ok(report.results.length<=2);assert.ok(report.context.includes("电子发票"));
  const expected=mode==="hybrid"?["vector","bm25"]:[mode];
  assert.deepEqual(report.results[0].channels,expected);
  await p.locator(".kb-hit").first().getByText("差旅政策.txt").waitFor();
  console.log("PASS retrieval",mode,report.results[0].channels,report.elapsed_ms+" ms");
 }
 await p.locator(".kb-context summary").click();await p.screenshot({path:path+"lab.png",fullPage:true});
 await button("查看原文 ↗").first().click();
 await p.locator(".reader .hit").filter({hasText:"电子发票"}).waitFor();
 await button("关闭 ×").click();
 await p.setViewportSize({width:390,height:844});
 assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),"lab overflow");
 await button("文档管理").click();await state("差旅政策.txt","ready");
 assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),"files overflow");
 await p.screenshot({path:path+"mobile.png",fullPage:true});
 await p.setViewportSize({width:1440,height:980});
 const api=origin+"/api/libraries/"+created;
 assert.deepEqual(await (await p.request.get(api+"/threads",{headers})).json(),[]);
 await button("删除",row("差旅政策.txt")).click();await button("确认删除").click();
 await row("差旅政策.txt").waitFor({state:"detached"});
 const check=await p.request.post(api+"/probe",{headers,data:{question:"报销",mode:"bm25"}});
 assert.equal((await check.json()).results.length,0);
 await button("知识问答").click();
 await p.locator(".navitem.active").filter({hasText:name}).waitFor();
 assert.deepEqual(errors,[]);
 console.log("PASS mobile widths, no thread creation, confirmed deletion, BM25 cleanup, return to chat");
} catch(e){
 await p.screenshot({path:path+"failure.png",fullPage:true}).catch(()=>{});
 throw e;
} finally {
 if(created&&headers){
   const url=origin+"/api/libraries/"+created;
   const info=await p.request.get(url,{headers});
   if(info.ok() && (await info.json()).name===name){
     assert.equal((await p.request.delete(url,{headers})).status(),204);
     console.log("PASS removed only this test library");
   }
 }
 await browser.close();
}
