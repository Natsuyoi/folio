"""Read-only check on the original deployment against the gateway."""
import os
import httpx
with httpx.Client(base_url="http://127.0.0.1:8080/api",trust_env=False,timeout=90) as client:
    auth=client.post("/auth/login",json={"username":"demo","password":os.environ["DEMO_PASSWORD"]}).raise_for_status().json()
    client.headers["Authorization"]="Bearer "+auth["token"]
    print(client.get("/runtime").raise_for_status().json())
    count=0
    for lib in client.get("/libraries").raise_for_status().json():
        path="/libraries/"+lib["id"]
        for thread in client.get(path+"/threads").raise_for_status().json():
            for turn in client.get("/threads/"+thread["id"]+"/turns").raise_for_status().json():
                for ref in turn["refs"]:
                    data=client.get("/chunks/"+ref["id"]+"/source").raise_for_status().json()
                    assert any(c["id"]==ref["id"] and c["body"]==ref["text"] for c in data["chunks"])
                    count+=1
    assert count>0
    print("PASS legacy references and source text:",count)
