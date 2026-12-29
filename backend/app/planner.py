"""Allow only a single model-selected, owner-scoped read operation per turn."""
import os
import json
import httpx
from sqlalchemy import select
from . import rag
from .db import DB, Document, Library

TOOLS = {
    "library_stats": "统计当前库的文档总数、就绪数、分块数",
    "list_documents": "查看当前知识库的文件名和状态",
    "search_knowledge": "将问题改写为适合知识库检索的简短独立问题"
}


def schema(name):
    fields = {"query":{"type":"string","maxLength":300}} if name=="search_knowledge" else {}
    return {"type":"function","function":{"name":name,"description":TOOLS[name],
        "parameters":{"type":"object","properties":fields,"required":list(fields),"additionalProperties":False}}}


def validate(call):
    fn = call["function"]
    name = fn["name"]
    args = json.loads(fn["arguments"])
    if name not in TOOLS or not isinstance(args,dict):
        raise ValueError("unsupported tool")
    if name=="search_knowledge":
        q = args["query"]
        if set(args)!={"query"} or not isinstance(q,str) or not 0<len(q.strip())<=300:
            raise ValueError("invalid query")
    elif args:
        raise ValueError("unexpected arguments")
    return name, args


async def choose(question):
    async with httpx.AsyncClient(timeout=12) as client:
        r = await client.post(rag.BASE+"/chat/completions",
            headers={"Authorization":"Bearer "+rag.KEY},
            json={"model":rag.MODEL,"tools":[schema(n) for n in TOOLS],"tool_choice":"required",
                  "messages":[{"role":"system","content":"仅选择一个工具。一般问题选 search_knowledge，保留专名、时间和数值。"},
                              {"role":"user","content":question}],"max_tokens":256})
        r.raise_for_status()
        calls = r.json()["choices"][0]["message"]["tool_calls"]
        if len(calls)!=1:
            raise ValueError("one call only")
        return validate(calls[0])


def inventory(owner,lib):
    with DB() as db:
        rows=db.execute(select(Document.name, Document.state).join(Library).where(
            Library.id==lib, Library.owner==owner).order_by(Document.created).limit(20))
        return {"files":[{"name":n,"state":s} for n,s in rows]}
