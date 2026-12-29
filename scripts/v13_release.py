"""Package only Folio deliverables, not the local database, keys, models or caches."""
import difflib, hashlib, zipfile, os
from pathlib import Path

root=Path(__file__).resolve().parents[1]
os.chdir(root)
out=Path("verification/v13")
out.mkdir(exist_ok=True,parents=True)
package=Path("folio-v1.3.zip")
files=[Path(f) for f in [".env.example",".gitignore","README.md","README_EN.md","CHANGELOG.md","LICENSE","docker-compose.yml","nginx.conf"]]
for folder in ["backend","frontend","scripts","docs",".github"]:
    for parent,dirs,names in os.walk(folder):
        dirs[:]=[d for d in dirs if d not in {"node_modules","__pycache__",".next","data",".pytest_cache",".venv"}]
        for n in names:
            p=Path(parent,n)
            if folder=="docs" and n not in {"deploy.md","architecture.md","home.png","desk.png","answer.png","lab.png","library.png"}: continue
            if folder=="scripts" and n not in {"package.json","package-lock.json","v13_browser.mjs","v13_screens.mjs","v13_restore.py","v13_release.py","v12_browser.mjs","v12_data_check.py","v11_browser.mjs","v11_e2e.py","v11_legacy_check.py"}: continue
            if n.startswith(".env") or p.is_symlink():continue
            if n in {"Dockerfile",".dockerignore","requirements.txt"} or p.suffix in {".js",".mjs",".py",".tsx",".ts",".css",".md",".json",".yml",".png",".ps1"}:
                files.append(p)
files.sort()
import re
for p in files:
    data=p.read_bytes()
    if re.search(rb"sk-[A-Za-z0-9_-]{24,}",data):
        raise RuntimeError(f"possible key in {p}")
    for key in ("OPENAI_API_KEY","DEMO_PASSWORD","JWT_SECRET","EMBEDDING_API_KEY"):
        secret=os.getenv(key,"").encode()
        if len(secret)>=10 and secret in data:
            raise RuntimeError(f"credential in {p}")
for doc in ("README.md","README_EN.md"):
    for path in re.findall(r"\]\(([^)]+)\)",Path(doc).read_text(encoding="utf8")):
        if not path.startswith(("https://","http://")):assert Path(path) in files,path
print("PASS credential and README file link checks")
def sha(data):return hashlib.sha256(data).hexdigest()
def readback(p):
    b=p.read_bytes()
    head=b[:8].hex() if p.suffix in {".png",".zip",".sqlite"} else b.decode("utf-8-sig","replace").splitlines()[0][:128]
    return f"{p.as_posix()} | {len(b)} | {sha(b)} | {head}"
with zipfile.ZipFile(package,"w",compression=zipfile.ZIP_DEFLATED) as z:
    for p in files:z.write(p,p.as_posix())
with zipfile.ZipFile(package) as z:
    assert z.testzip() is None
    for p in files:assert z.read(p.as_posix())==p.read_bytes()
print("PASS readback of",len(files),"source archive entries")
print(readback(package))

baseline = Path(".run/v13/baseline.zip")
if not baseline.is_file():
    raise SystemExit(0)
patch = out / "upgrade.diff"
with zipfile.ZipFile(baseline) as old, zipfile.ZipFile(package) as new, patch.open("w", encoding="utf8", newline="\n") as diff:
    for name in sorted(set(old.namelist()) | set(new.namelist())):
        left = old.read(name) if name in old.namelist() else b""
        right = new.read(name) if name in new.namelist() else b""
        if left == right:
            continue
        before = "a/" + name if name in old.namelist() else "/dev/null"
        after = "b/" + name if name in new.namelist() else "/dev/null"
        if name.endswith(".png"):
            print(f"Binary files {before} and {after} differ", file=diff)
            continue
        def lines(data):
            return [s + "\n" for s in data.decode("utf-8-sig").splitlines()]
        diff.writelines(difflib.unified_diff(lines(left), lines(right), before, after))
print(readback(patch))

record = out / "verification-record.txt"
with record.open("w", encoding="utf8", newline="\n") as log:
    def emit(line):
        print(line, file=log)
    emit("Folio V1.3 | Docker Compose / Nginx / OpenAI-compatible API | verification")
    emit("PARENT_PATH=<not supplied> PARENT_SHA256=<not supplied> NEXT_REVISION=<not supplied> CANDIDATE_PATH=<not supplied>")
    emit("Worker: Codex local CLI / PowerShell; browser: Chrome + Playwright. Root: " + str(root))
    emit("Local source baseline: folio-v1.2.zip. Normalized text diff uses LF. Binary changes listed separately.")
    emit("Readback: relative path | bytes | SHA-256 | first line (max 128 chars) or binary signature")
    for p in [*files, Path("folio-v1.2.zip"), baseline, baseline.with_name("before.sqlite"),
              baseline.with_name("after.sqlite"), package, patch, *sorted(out.glob("*.png"))]:
        if p.exists():
            emit(readback(p))
    emit("\nCommands: stdout and stderr combined, followed by exit status.")
    for p in sorted(out.glob("*.txt")):
        if p == record or p.name == "release.txt":
            continue
        emit("\n--- " + readback(p))
        emit(p.read_text(encoding="utf-8-sig", errors="replace"))
    needed = ["backup","suite-final","rebuild","redeploy","guest-final","management-final","screens","legacy","chat","data","rollback","provider4","format"]
    def successful(name):
        p = out / (name + ".txt")
        return p.is_file() and p.read_text(encoding="utf-8-sig").rstrip().endswith("exit=0")
    if all(map(successful, needed)):
        emit("Judgement: PASS recorded deployment, browser workflows, chat regression, legacy rows and isolated rollback.")
        emit("The live database was not rolled back. Recovery compared each restored file and database snapshot byte-for-byte by SHA-256.")
        emit("Scope: local single-node remote chat + local BGE-M3 deployment; synthetic retrieval examples are not a production accuracy estimate.")
    else:
        emit("Incomplete verification: " + str([n for n in needed if not successful(n)]))
    emit("Failures preserved: initial probe environment not forwarded, corrected. Two provider model IDs returned 403 (permission and preauthorization); selected a different advertised model, verified streamed content. Offline Prettier cache miss; pinned online format succeeded before final build. No public DNS, remote GitHub push or hosted CI execution.")
print(readback(record))
