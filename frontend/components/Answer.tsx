import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {Ref} from "../lib/api";
type Node = {type:string;value?:string;url?:string;children?:Node[]};
// Rewrite only ordinary text nodes; never interpret citation syntax in code or links.
function linkCitations(){
 return (root:Node)=>{
  function visit(node:Node){
   if(!node.children || node.type==="link" || node.type==="linkReference")return;
   node.children=node.children.flatMap((child):Node[]=>{
    if(child.type!=="text" || !child.value){visit(child);return [child]}
    return child.value.split(/(\[\d+\])/g).filter(Boolean).map(s=>
     /^\[\d+\]$/.test(s)?{type:"link",url:"#folio-source-"+s.slice(1,-1),children:[{type:"text",value:s}]}:{type:"text",value:s});
   });
  }
  visit(root);
 };
}
export default function Answer({body,refs,read}:{body:string,refs:Ref[],read:(id:string)=>void}){
 return <div className="markdown"><Markdown remarkPlugins={[remarkGfm,linkCitations]} skipHtml components={{
 img:({alt})=><span>{alt}</span>,
 a:({href,children})=>{const m=/^#folio-source-(\d+)$/.exec(href||"");if(m){const r=refs[Number(m[1])-1];return r?<button className="cite" onClick={()=>read(r.id)}>{children}</button>:<span>{children}</span>}
 return <a href={href} rel="noopener noreferrer">{children}</a>}
 }}>{body}</Markdown></div>
}
