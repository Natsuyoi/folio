"use client";
import {useState,useEffect} from "react";
import {api,request} from "../lib/api";
type Source={name:string,page:number,doc_id:string,original_available:boolean,chunks:{id:string,seq:number,body:string}[]};
export default function SourceReader({cid,token,close}:{cid:string,token:string,close:()=>void}){
 const [data,D]=useState<Source|null>(null),[error,E]=useState("");
 useEffect(()=>{let live=true;api<Source>("/chunks/"+cid+"/source",token).then(x=>{if(live)D(x)}).catch(e=>{if(live)E(e.message)});return()=>{live=false}},[cid,token]);
 useEffect(()=>{if(data)document.getElementById("source-"+cid)?.scrollIntoView({block:"nearest"})},[data,cid]);
 async function download(){if(!data)return;try{const b=await (await request("/documents/"+data.doc_id+"/original",token)).blob();const url=URL.createObjectURL(b);const a=document.createElement("a");a.href=url;a.download=data.name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(e){E(String(e))}}
 return <div className="overlay"><section role="dialog" aria-modal="true" aria-label="文档原文" className="modal reader"><button onClick={close}>关闭 ×</button><h2>{data?.name||"文档原文"}</h2>{error&&<p role="alert">{error}</p>}{data&&<><small>第 {data.page} 页 · 引用片段已高亮</small>{data.chunks.map(c=><p key={c.id} id={"source-"+c.id} className={c.id===cid?"hit":""}>{c.body}</p>)}{data.original_available?<button onClick={download}>下载原文件</button>:<small>旧版文档仅保留解析文本。</small>}</>}</section></div>
}
