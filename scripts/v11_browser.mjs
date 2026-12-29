import {chromium} from "playwright-core";
import assert from "node:assert/strict";
const b=await chromium.launch({executablePath:process.env.BROWSER_EXE});
try{
 const p=await b.newPage({viewport:{width:1440,height:980}});p.setDefaultTimeout(120000);
 const errors=[];p.on("pageerror",e=>errors.push(e.message));
 await p.goto((process.env.FOLIO_ORIGIN||"http://127.0.0.1:8080")+"/?login");
 await p.getByLabel("用户名").fill("demo");await p.getByLabel("密码").fill(process.env.DEMO_PASSWORD);
 await p.getByRole("button",{name:"登录 →"}).click();
 await p.getByRole("button",{name:new RegExp(process.env.TEST_LIB)}).click();
 await p.getByText("模型回答",{exact:true}).first().waitFor();
 await p.getByRole("button",{name:"查看原文 ↗"}).first().click();
 await p.locator(".reader .hit").waitFor();
 await p.screenshot({path:(process.env.FOLIO_SCREENSHOTS || "verification/v11")+"/source.png"});
 await p.getByRole("button",{name:"关闭 ×"}).click();
 await p.getByRole("button",{name:"重新生成"}).last().click();
 await p.getByRole("button",{name:"停止生成"}).click();
 await p.getByText("已停止",{exact:true}).last().waitFor();
 await p.getByRole("button",{name:"重新生成"}).last().click();
 await p.getByRole("button",{name:"停止生成"}).waitFor({state:"hidden"});
 await p.waitForFunction(()=>document.querySelectorAll(".response .markdown p").length>=2 && document.querySelectorAll(".turn").length===4 && document.querySelectorAll(".turn")[3].textContent.includes("模型回答"));
 await p.reload();await p.getByRole("button",{name:new RegExp(process.env.TEST_LIB)}).click();
 await p.getByText("模型回答",{exact:true}).last().waitFor();
 assert.equal(errors.length,0);await p.screenshot({path:(process.env.FOLIO_SCREENSHOTS || "verification/v11")+"/chat.png"});
 console.log("PASS browser: source highlighting / stop / regenerate / Markdown / history reload");
}finally{await b.close()}
