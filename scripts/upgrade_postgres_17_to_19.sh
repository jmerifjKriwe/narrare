#!/usr/bin/env bash
# Run beside the release file, never inside a build context. Python 3.10+
# (standard library only) handles untrusted text; no state file is sourced.
set -euo pipefail
umask 077
exec python3 - "$@" 3<&0 <<'PYTHON'
import argparse
import fcntl
import stat
import signal
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

PREFIX = "narrare-pg19-upgrade "
LABEL = "narrare.pg19-upgrade."
NEW = "docker-compose.release.yml"
ROOT = Path.cwd()
POINTER = ROOT / ".narrare-pg19-upgrade.run"
JOURNAL = ROOT / ".narrare-pg19-upgrade.pending"
ID = r"[0-9a-f]{32}"
UTC = r"\d{8}T\d{12}Z"
DIGEST = r"sha256:[0-9a-f]{64}"
IDENT = r"[a-z_][a-z0-9_]{0,62}"
LIMIT = 5 * 1024**3
FILES = ("state.env", "previous.yml", "source.txt", "target.txt",
         "target-migrated.txt", "report", "reference.list")
SECRETS = ("recovery.env","migration.env","postgres.env","verify.env")
SETTINGS = ("SET TimeZone='UTC'; SET DateStyle='ISO, YMD'; "
            "SET extra_float_digits=3; SET bytea_output='hex'; ")
PG = "/var/lib/postgresql"
class Refusal(ValueError):
    pass

class Oversize(Refusal):
    pass

def require(ok, reason):
    if not ok:
        raise Refusal(reason)

def inject(step):
    require(os.getenv("PG19_FAIL_AFTER") != step, "interrupted after "+step)

def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")

def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for part in iter(lambda:stream.read(1024*1024),b""):
            h.update(part)
    return "sha256:"+h.hexdigest()

def write(path, data):
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,prefix=".pg19-write-") as f:
            tmp=Path(f.name)
            f.write(data.encode() if isinstance(data,str) else data)
        os.replace(tmp,path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)

def previous_bytes(path):
    raw=Path(path).read_bytes()
    # The unmodified file is archived. Support plain Compose variable references,
    # including a required-variable diagnostic or an empty optional default.
    sensitive=r"""(?i)\b\w*(?:password|secret_key|api_key|database_url|token)["']?\s*[:=]\s*(.*)"""
    reference=r"\$\{[A-Za-z_][A-Za-z_0-9]*(?::?\?[^{}]*|:?-)?\}"
    for line in raw.decode().splitlines():
        require(not re.search(r"://[^/\s:]+:[^/\s]+@",line),"embedded credential in previous compose")
        match=re.search(sensitive,line)
        if match:
            value=match[1].strip().strip("'\"")
            require(re.fullmatch(reference,value),"embedded credential in previous compose")
    return raw

def docker(*args,data=None,output=None,optional=False,env=None):
    raw = isinstance(data,bytes)
    result = subprocess.run(["docker",*args],env=env,stderr=subprocess.DEVNULL,
        stdout=output or subprocess.PIPE,stdin=None if raw else data or subprocess.DEVNULL,
        input=data if raw else None)
    if result.returncode and optional:
        return None
    require(not result.returncode, "docker "+args[0]+" failed")
    return "" if output else result.stdout.decode().rstrip("\n")

def literals(row):
    fields=row.split("|",6)
    if len(fields)!=7 or fields[0]!="constraint" or fields[3]!="c":
        return None
    col={("notes","ck_notes_ck_notes_note_type"):"note_type",
         ("voice_profiles","ck_voice_profiles_subject_kind"):"subject_kind"}.get(tuple(fields[1:3]))
    if not col:
        return None
    head=f"CHECK ((({col})::text = ANY ("
    for start,token,end in [
        ("(ARRAY[",r"'((?:[^']|'')*)'::character varying","])::text[])))"),
        ("ARRAY[",r"\('((?:[^']|'')*)'::character varying\)::text","])))"),
    ]:
        text=fields[-1]
        if not text.startswith(head+start) or not text.endswith(end):
            continue
        body=text[len(head+start):-len(end)]
        values=set()
        pos=0
        while True:
            match=re.compile(token).match(body,pos)
            if not match:
                return None
            values.add(match[1].replace("''","'"))
            pos=match.end()
            if pos==len(body):
                return fields[:-1],values
            if not body.startswith(", ",pos):
                return None
            pos+=2
    return None

def equivalent(left,right):
    if len(left)!=len(right):
        return False
    for a,b in zip(left,right):
        if a!=b:
            parsed=literals(a)
            if parsed is None or parsed!=literals(b):
                return False
    return True

def filter_toc(toc,reference):
    def parse(text):
        seen,entries,comments,keep=set(),[],[],[]
        for line in text.splitlines(keepends=True):
            if line.startswith(";") or line=="\n":
                keep.append(line)
                continue
            m=re.fullmatch(r"([1-9]\d*); (\d+) \d+ ([^\r\n\x00]+)\n",line)
            require(m and m[1] not in seen,"malformed archive inventory")
            seen.add(m[1])
            entry=m[3].rstrip(" ")
            entries.append((m[2],entry))
            if entry.startswith("COMMENT"):
                comments.append(entry)
            else:
                keep.append(line)
        require(sorted(comments)==["COMMENT - EXTENSION "+n for n in ("pg_trgm","unaccent","vector")],
                "unexpected extension comments")
        return entries,"".join(keep)
    actual,filtered=parse(toc)
    require(actual==parse(reference)[0],"archive inventory mismatch")
    return filtered

def restore_archive(container,user,db,filtered,archive):
    path="/tmp/narrare-"+db+".list"
    docker("exec","-i",container,"sh","-ec",'umask 077; cat > "$1"', "sh",path,data=filtered.encode())
    try:
        docker("exec","-i",container,"pg_restore","--exit-on-error","--single-transaction",
               "--no-owner","--no-acl","-L",path,"-U",user,"-d",db,data=archive)
    finally:
        docker("exec",container,"rm","-f",path)

# Compose interpolation, including explicit URLs, is resolved by Compose.
# Only the image's parser receives the complete private configuration.
PARSE=r"""
import json,sys
from urllib.parse import urlsplit,urlunsplit,unquote
cfg=json.load(sys.stdin)
services=cfg["services"]
if set(services)!={"app","migrate","postgres"}:raise ValueError()
pg=services["postgres"]
app=services["app"]
migration=services.get("migrate")
p=pg["environment"]
if sys.argv[1]=="/var/lib/postgresql" and pg.get("user")!="999:999":raise ValueError()
if "PGDATA" in p or len(pg["volumes"])!=1:raise ValueError()
if any(m["target"] not in ("/backups","/archives","/var/lib/narrare/models") for m in app["volumes"]):raise ValueError()
if migration and any(m["target"] not in ("/backups",migration["environment"].get("NARRE_LEGACY_PGDATA")) for m in migration["volumes"]):raise ValueError()
db,user=p["POSTGRES_DB"],p["POSTGRES_USER"]
def emit(k,v):
    if not isinstance(v,str) or "\n" in v or "\r" in v:raise ValueError()
    print(k+"="+v)
def mount(service,target):
    [m]=[x for x in service["volumes"] if x["target"]==target]
    if m["type"]!="volume":raise ValueError()
    return cfg["volumes"][m["source"]]["name"]
emit("PROJECT",cfg["name"])
emit("DB",db)
emit("USER",user)
emit("PASSWORD",p["POSTGRES_PASSWORD"])
emit("IMAGE",pg["image"])
emit("APP",app["image"])
emit("DATA",mount(pg,sys.argv[1]))
for k,path in [("BACKUPS","/backups"),("MODELS","/var/lib/narrare/models"),("ARCHIVES","/archives")]:
    if k!="ARCHIVES" or any(v["target"]==path for v in app["volumes"]):emit(k,mount(app,path))
if migration and (migration["image"]!=app["image"] or mount(migration,"/backups")!=mount(app,"/backups")): raise ValueError()
if migration and migration["environment"].get("NARRE_LEGACY_PGDATA"):
    path=migration["environment"]["NARRE_LEGACY_PGDATA"]
    if path!="/legacy-pgdata" or not all(v.get("read_only") for v in migration["volumes"] if v["target"]==path):raise ValueError()
    emit("GUARD",mount(migration,path))
def resolve(env,key):
    url=env.get(key)
    if url:
        u=urlsplit(url)
        if u.scheme!="postgresql+asyncpg" or not u.username or not u.password:raise ValueError()
        if key=="NARRE_MIGRATION_DATABASE_URL" and unquote(u.password)!=p["POSTGRES_PASSWORD"]:raise ValueError()
        if u.hostname!="postgres" or u.port not in (None,5432) or unquote(u.path)!="/"+db or u.query or u.fragment:raise ValueError()
        env[key]=urlunsplit((u.scheme,u.netloc.rsplit("@",1)[0]+"@127.0.0.1:5432",u.path,"",""))
        if key=="NARRE_DATABASE_URL":
            for k,v in (("NARRE_DB_USER",unquote(u.username)),("NARRE_DB_PASSWORD",unquote(u.password)),("NARRE_DB_NAME",db)):
                if env.setdefault(k,v)!=v:raise ValueError()
        return unquote(u.username)
    if key!="NARRE_DATABASE_URL" or env["NARRE_DB_NAME"]!=db or env["NARRE_DB_HOST"]!="postgres" or env.get("NARRE_DB_PORT","5432")!="5432":raise ValueError()
    return env["NARRE_DB_USER"]
runtime=None
for kind,svc in [("APP",app),("MIG",migration)]:
    if not svc:continue
    e=svc["environment"].copy()
    role=resolve(e,"NARRE_DATABASE_URL")
    if kind=="APP":
        runtime=role
        password=e["NARRE_DB_PASSWORD"]
        emit("RUNTIME",role)
        if e.get("NARRE_MIGRATION_DATABASE_URL"):raise ValueError()
    elif e.get("NARRE_DB_PASSWORD")!=password or role!=runtime or role==user or resolve(e,"NARRE_MIGRATION_DATABASE_URL")!=user:raise ValueError()
    e["NARRE_DB_HOST"]="127.0.0.1"
    for k,v in e.items():
        if v is not None:emit(kind+"_"+k,v)
for port in app.get("ports",[]):
    if port["target"]==8000:
        emit("PORT",str(port["published"]))
        emit("IP",port.get("host_ip") or "127.0.0.1")
"""

def pairs(text):
    result={}
    for line in text.splitlines():
        key,sep,value=line.partition("=")
        require(sep and key not in result,"invalid or duplicate state key")
        result[key]=value
    return result

def validate(s):
    for k,v in s.items():
        require(re.fullmatch(r"[A-Z][A-Z0-9_]*=[A-Za-z0-9_.:@/-]*",k+"="+v),"invalid state")
        if k.endswith("_SHA256") or k.endswith("_ID") and k.startswith("IMAGE"):
            require(re.fullmatch(DIGEST,v),"invalid state digest")
        if k.endswith("_UTC") or k=="TARGET_ADMITTED":
            require(re.fullmatch(UTC,v),"invalid state timestamp")
    run=s["RUN_ID"]
    require(re.fullmatch(ID,run) and s["TARGET"]=="restore_"+run and s["PREVIOUS"]=="previous_"+run,
            "invalid state run")
    require(s["DUMP"]=="narrare.dump" and s.get("RETURN_STEP","0") in "012345" and
            len(s.get("RETURN_STEP","0"))==1,"invalid state path or step")

def manifest(base):
    return "".join(sha(base/n)[7:]+"  "+n+"\n" for n in FILES if (base/n).is_file())

def unpack(package,work,ptr,*,verify_only=False):
    with tempfile.TemporaryDirectory(dir=work.parent) as tmp:
        base=Path(tmp)
        with tarfile.open(package,"r:") as tar:
            for m in tar:
                require(m.isfile() and m.name in (*FILES,"SHA256SUMS") and not (base/m.name).exists(),
                        "invalid package member")
                with tar.extractfile(m) as src,(base/m.name).open("xb") as dst:
                    shutil.copyfileobj(src,dst)
        require((base/"SHA256SUMS").read_text()==manifest(base),"package manifest mismatch")
        state=pairs((base/"state.env").read_text())
        validate(state)
        require(state["RUN_ID"]==ptr["RUN_ID"] and state["PROJECT"]==ptr["PROJECT"] and
                sha(base/"state.env")==ptr["STATE_SHA256"] and
                sha(base/"SHA256SUMS")==ptr["MANIFEST_SHA256"] and
                sha(base/"previous.yml")==state["PREVIOUS_COMPOSE_SHA256"],"package binding mismatch")
        if verify_only:
            return
        work.mkdir(exist_ok=True,mode=0o700)
        # A successor run retires its predecessor's artifacts only under
        # the same redo record as the new state and package.
        for name in FILES:
            if not (base/name).exists():
                (work/name).unlink(missing_ok=True)
        for f in base.iterdir():
            os.replace(f,work/f.name)
class Upgrade:
    def __init__(self,args):
        self.args=args
        self.mode=args.mode
        self.work=Path(args.work_dir).resolve()
        # Non-strict resolve may leave a symlink loop unresolved.
        try:
            self.work.stat()
        except FileNotFoundError:
            pass
        self.status=self.mode=="status"
        self.state=self.work/"state.env"
        self.dump=self.work/"narrare.dump"
        self.s={}
        self.evidence=None
        self.ids={}
        self.project=None
        self.target=None
        self.mark=""
        self.stage=""
        self.catalog={}
        self.held=False
        self.running=None
        self.recovered=False

    def clean(self):
        for tmp in self.work.glob(".pg19-write-*"):
            tmp.unlink(missing_ok=True)
        for name in SECRETS:
            (self.work/name).unlink(missing_ok=True)

    def publish(self,body):
        # The installation journal is a redo record. It binds a complete
        # archive, never a set of partially replaced files. Replay is idempotent.
        ptr=pairs(body)
        require(ptr["WORK"]==str(self.work),"another work dir holds the run")
        require(re.fullmatch(ID,ptr["RUN_ID"]) and re.fullmatch(r"[a-z0-9][a-z0-9_-]*",ptr["PROJECT"]),
                "invalid pending pointer")
        package=Path(ptr["EVIDENCE"])/f"narrare-pg19-{ptr['PROJECT']}-{ptr['RUN_ID']}.tar"
        staged=package.with_suffix(".pending")
        # A crash before publishing a *new* journal can leave an unrelated
        # staged archive beside the package selected for lost-work recovery.
        if staged.is_file() and not staged.is_symlink() and sha(staged)==ptr["PACKAGE_SHA256"]:
            os.replace(staged,package)
        else:
            require(package.is_file() and not package.is_symlink() and sha(package)==ptr["PACKAGE_SHA256"],
                    "pending package mismatch")
        unpack(package,self.work,ptr)
        checks=self.work/"SHA256SUMS"
        require(sha(self.state)==ptr["STATE_SHA256"] and sha(checks)==ptr["MANIFEST_SHA256"]
                and checks.read_text()==manifest(self.work),"pending manifest mismatch")
        write(POINTER,body)
        JOURNAL.unlink()

    def commit(self,*,files=None,fresh=False,**changes):
        files=files or {}
        self.s.update({k:str(v) for k,v in changes.items()})
        validate(self.s)
        body="".join(k+"="+v+"\n" for k,v in sorted(self.s.items()))
        with tempfile.TemporaryDirectory(dir=self.evidence) as tmp:
            stage=Path(tmp)
            (stage/"state.env").write_text(body)
            for name in FILES[1:]:
                path=self.work/name
                if name in files:
                    data=files[name]
                    (stage/name).write_bytes(data if isinstance(data,bytes) else data.encode())
                elif not fresh and path.exists():
                    require(path.is_file() and not path.is_symlink(),"unsafe state file")
                    shutil.copyfile(path,stage/name)
            (stage/"SHA256SUMS").write_text(manifest(stage))
            archive=stage/"package.tar"
            with tarfile.open(archive,"w") as tar:
                for n in (*FILES,"SHA256SUMS"):
                    if (stage/n).exists():
                        tar.add(stage/n,arcname=n,recursive=False)
            pointer=(f"RUN_ID={self.run}\nPROJECT={self.project}\nWORK={self.work}\nEVIDENCE={self.evidence}\n"
                     f"STATE_SHA256={sha(stage/'state.env')}\nMANIFEST_SHA256={sha(stage/'SHA256SUMS')}\n"
                     f"PACKAGE_SHA256={sha(archive)}\n")
            os.replace(archive,self.package.with_suffix(".pending"))
            write(JOURNAL,pointer)
        self.publish(pointer)

    def load(self):
        a=self.args
        for parent in (self.work,*self.work.parents):
            require(not any((parent/n).exists() for n in (".git",".dockerignore","Dockerfile")),
                    "work dir under build context")
        require(self.work!=ROOT and not ROOT.is_relative_to(self.work),"unsafe work dir")
        if not self.status and (JOURNAL.exists() or POINTER.exists()):
            trusted=pairs((JOURNAL if JOURNAL.exists() else POINTER).read_text())
            require(trusted["WORK"]==str(self.work),"another work dir holds the run")
            self.clean_allowed=True
            self.clean()
        pending=JOURNAL.exists()
        require(not (pending and self.status),"pending state publication")
        pointer=JOURNAL if pending else POINTER
        ptr=pairs(pointer.read_text()) if pointer.exists() else {}
        require(not ptr or ptr["WORK"]==str(self.work),"another work dir holds the run")
        self.evidence=Path(a.evidence_dir or ptr.get("EVIDENCE",".")).resolve()
        require(str(self.evidence).splitlines()==[str(self.evidence)] and
                self.evidence.is_dir() and not self.evidence.is_relative_to(ROOT) and
                not self.evidence.is_relative_to(self.work),"external evidence directory required")
        if ptr:
            self.project=ptr["PROJECT"]
            self.run=ptr["RUN_ID"]
            require(re.fullmatch(ID,self.run) and re.fullmatch(r"[a-z0-9][a-z0-9_-]*",self.project),"invalid pointer")
            package=self.package
            if self.status and package.exists():
                require(package.is_file() and not package.is_symlink() and
                        sha(package)==ptr["PACKAGE_SHA256"],"package binding mismatch")
                unpack(package,self.preview,ptr)
                if not self.state.exists():
                    self.work=self.preview
                    self.state=self.preview/"state.env"
            if pending and str(self.evidence)==ptr["EVIDENCE"]:
                self.publish(JOURNAL.read_text())
            elif not self.state.exists() or pending:
                # Only a fully verified tar may relocate a recovery or an
                # interrupted publication. Keep the journal's exact hashes.
                require(package.is_file() and not package.is_symlink() and
                        sha(package)==ptr["PACKAGE_SHA256"],"package manifest or binding unavailable")
                unpack(package,self.work,ptr,verify_only=True)
                ptr["EVIDENCE"]=str(self.evidence)
                body="".join(k+"="+v+"\n" for k,v in ptr.items())
                write(JOURNAL,body)
                self.publish(body)
                self.recovered=True
            require(not any(f.is_symlink() for f in self.work.iterdir()),"unsafe state file")
            require(sha(self.state)==ptr["STATE_SHA256"],"state pointer mismatch")
            self.s=pairs(self.state.read_text())
            validate(self.s)
            require(self.run==self.s["RUN_ID"] and self.project==self.s["PROJECT"],"state binding mismatch")
            checks=self.work/"SHA256SUMS"
            require(sha(checks)==ptr["MANIFEST_SHA256"],"state manifest binding mismatch")
            expected=checks.read_text()
            actual=manifest(self.work)
            if actual!=expected:
                # A partially written M is disposable; never trust it for E.
                def without_m(text):
                    return [x for x in text.splitlines() if not x.endswith("  target-migrated.txt")]
                require(self.mode=="upgrade" and not self.s.get("PROMOTED_UTC") and
                        without_m(expected)==without_m(actual),"state or report manifest mismatch")
                self.s.pop("TARGET_MIGRATED_SHA256",None)
            require(sha(self.work/"previous.yml")==self.s["PREVIOUS_COMPOSE_SHA256"],"previous file changed")
        else:
            require(self.mode=="upgrade","no bound state or package")
            require(not self.work.exists() or not any(self.work.iterdir()),"unbound state")
            self.work.mkdir(mode=0o700,parents=True,exist_ok=True)
        if not self.status:
            self.clean_allowed=True
            self.clean()
            self.work.chmod(0o700)
        self.previous=a.previous_compose or self.s["PREVIOUS_FILE"]
        require(Path(self.previous).resolve().parent==ROOT and re.fullmatch(r"[\w./-]+",self.previous),
                "previous compose must be in installation directory")
        self.old=a.previous_image or self.s["PREVIOUS_APP_IMAGE"]
        self.app=a.app_image or self.s["APP_IMAGE"]
        for image in (self.old,self.app):
            self.image(image)
        env={}
        for line in Path(".env").read_text().splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                key,sep,value=line.partition("=")
                key=key.strip().removeprefix("export ")
                require(sep and key not in env,"ambiguous .env")
                env[key]=value.strip().strip("'\"")
        require(env.get("NARRE_IMAGE")==self.app,"NARRE_IMAGE must bind app digest")
        require("NARRE_MIGRATION_VERIFY" not in env and env.get("NARRE_NEW_INSTALLATION","").lower()!="true",
                "unsafe installation declaration")
        self.env=env
        self.key=env["NARRE_SECRET_KEY"]

    @property
    def package(self):
        return self.evidence/f"narrare-pg19-{self.project}-{self.run}.tar"

    def image(self,image):
        require(re.fullmatch(r"[a-zA-Z0-9][\w./:-]*@"+DIGEST,image),"image digest required")
        if image not in self.ids:
            value=docker("image","inspect",image,"--format","{{.Id}}")
            require(re.fullmatch(DIGEST,value),"invalid local image ID")
            self.ids[image]=value
        return self.ids[image]

    def compose(self,old,*args):
        env={k:v for k,v in os.environ.items() if not k.startswith(("NARRE_","POSTGRES_","COMPOSE_"))}
        env["NARRE_IMAGE"]=self.old if old else self.app
        return docker("compose","-f",self.previous if old else NEW,*args,env=env)

    def start_stack(self,old):
        require(self.bindings_match(),"compose binding changed")
        self.compose(old,"up","-d","--wait",*(() if old else ("app",)))
        app=self.old if old else self.app
        for service,ref in (("postgres",self.pg17 if old else self.pg19),("migrate",app),("app",app)):
            ids=self.compose(old,"ps","--all","-q",service).splitlines()
            require(len(ids)==1,"missing or ambiguous Compose service "+service)
            info=self.info(ids[0])
            require(info and info["Image"]==self.image(ref),"Compose image mismatch: "+service)
            require(service=="migrate" or info["State"]["Running"],"Compose service not running: "+service)

    def once(self,*args,data=None,optional=False):
        # Split `run --rm` into create/start: even a very short parser or
        # migration cannot exit and disappear before .Image is inspected.
        ref=next(x for x in args if re.fullmatch(r"[a-zA-Z0-9][\w./:-]*@"+DIGEST,x))
        cid=docker("create","--rm",*args)
        try:
            require(self.info(cid)["Image"]==self.image(ref),"one-off image mismatch")
            return docker("start","-a",*(["-i"] if data is not None else []),cid,
                          data=data,optional=optional)
        except BaseException:
            docker("rm","-f",cid,optional=True)
            raise
    def config(self,old):
        text=self.compose(old,"config","--format","json")
        mount=PG+("/data" if old else "")
        result=self.once("-i","--network","none",self.app,".venv/bin/python","-c",PARSE,mount,
                      data=text.encode(),optional=True)
        require(result,"database, role or mount configuration invalid")
        cfg=pairs(result)
        require(cfg["APP"]==(self.old if old else self.app),"app image mismatch")
        for key in ("PROJECT","BACKUPS","MODELS","DATA","ARCHIVES"):
            require(re.fullmatch(r"[a-z0-9][a-zA-Z0-9_.-]*",cfg.get(key,"absent")),"unsafe volume or project")
        for key in ("USER","DB","RUNTIME"):
            require(re.fullmatch(IDENT,cfg[key]),"unsafe database or role name")
        require(cfg["DB"] not in ("postgres","template0","template1"),"reserved database")
        self.image(cfg["IMAGE"])
        return cfg

    def compose_floor(self):
        version=docker("compose","version","--short").lstrip("v")
        require(tuple(map(int,version.split("-")[0].split(".")[:3]))>=(2,26,0),"Compose 2.26.0 required")
    def identify(self):
        self.load()
        previous_bytes(self.previous)
        old=self.config(True)
        new=self.cfg=self.config(False)
        if "ARCHIVES" in old:
            require(old["ARCHIVES"]==new.get("ARCHIVES"),"archives binding changed")
        for key in ("PROJECT","BACKUPS","MODELS","DB","USER"):
            require(old[key]==new[key],key.lower()+" binding changed")
        require(new["APP_NARRE_SECRET_KEY"]==self.key and new.get("MIG_NARRE_MIGRATION_DATABASE_URL"),
                "secret key or migration configuration")
        for key,field in (("NARRE_DB_NAME","DB"),("NARRE_DB_USER","RUNTIME"),("POSTGRES_USER","USER")):
            require(self.env.get(key,new[field])==new[field],"environment binding changed: "+key)
        self.project=new["PROJECT"]
        self.db=new["DB"]
        self.user=new["USER"]
        self.pg17,self.pg19=old["IMAGE"],new["IMAGE"]
        self.vol=new["DATA"]
        self.legacy=old["DATA"]
        require(new.get("GUARD")==self.legacy,"wrong legacy guard mount configuration")
        require(len({self.legacy,self.vol,new["MODELS"],new["ARCHIVES"],new["BACKUPS"]})==5,
                "aliased volume configuration")
        self.names={r:f"narrare-pg19-{r}-{self.project}" for r in ("legacy","target","verify","migrate")}
        self.target=self.names["target"]
        self.source=self.names["legacy"]
        candidates=self.volumes("pgdata")
        selected=self.args.legacy_volume or self.s.get("LEGACY_VOLUME")
        require(selected or candidates,"no legacy volume")
        require(selected or len(candidates)==1,"ambiguous legacy volume")
        require((selected or candidates[0])==self.legacy and self.vol!=self.legacy,"wrong legacy mount")
        self.volume(self.legacy,"pgdata")
        self.bind=dict(RESOLVED_SHA256=self.config_hash(old,new),ENV_SHA256=sha(".env"),PROJECT=self.project,DB=self.db,LEGACY_VOLUME=self.legacy,LEGACY_MOUNT=PG+"/data",
                       NEW_DATA_VOLUME=self.vol,LEGACY_IMAGE=self.pg17,TARGET_IMAGE=self.pg19,
                       APP_IMAGE=self.app,PREVIOUS_APP_IMAGE=self.old,PREVIOUS_FILE=self.previous,
                       BACKUPS_VOLUME=new["BACKUPS"],MODELS_VOLUME=new["MODELS"],ARCHIVES_VOLUME=new["ARCHIVES"],
                       PREVIOUS_COMPOSE_SHA256=sha(self.previous),NEW_COMPOSE_SHA256=sha(NEW),
                       KEY_SHA256="sha256:"+hashlib.sha256(self.key.encode()).hexdigest(),
                       IMAGE_OLD_ID=self.image(self.old),IMAGE_APP_ID=self.image(self.app),
                       IMAGE_LEGACY_ID=self.image(self.pg17),IMAGE_TARGET_ID=self.image(self.pg19))
        for key,value in self.bind.items():
            require(not self.s or self.s.get(key)==value,"changed binding: "+key)
        # A killed invocation may leave the admission inspector occupying the
        # target name. Do not treat it as the maintenance server.
        self.clear_inspector()
        self.own("target")
        if self.status:
            self.held=bool(self.own("legacy"))
        else:
            for role in ("verify","migrate","legacy"):
                # A crash just after the release transaction leaves both
                # servers intact. Persist its marker before removing either.
                if role=="legacy" and self.s.get("PROMOTED_UTC") and self.own(role):
                    self.held=True
                    continue
                if self.remove(role) and role=="legacy" and self.s:
                    record=self.control()
                    require(record["LEGACY_SYSTEM_ID"]==self.s["LEGACY_SYSTEM_ID"],"legacy identifier")
                    if not self.s.get("DUMP_SHA256"):
                        self.commit(**record)
        attached=self.attached(self.legacy)
        require(len(attached)<=1,"second container attached to source")
        self.running=None
        if self.held:
            require(not attached or attached==[self.own("legacy")["Id"]],"foreign source attached")
        elif attached:
            info=self.info(attached[0])
            labels=info["Config"]["Labels"] if info else {}
            require(labels.get("com.docker.compose.project")==self.project and
                    labels.get("com.docker.compose.service")=="postgres" and info["Image"]==self.image(self.pg17),
                    "foreign container attached to source")
            self.running=attached[0]
        if self.mode=="upgrade":
            for app in self.services("app"):
                require(self.info(app)["Image"]==self.image(self.old),"previous app image mismatch")
        record=self.control(online=True) if self.held and attached else self.control()
        if self.s:
            require(record["LEGACY_SYSTEM_ID"]==self.s["LEGACY_SYSTEM_ID"],"legacy identifier mismatch")
        self.record=record
        self.layout=self.ownership()
        if not self.s.get("RELEASED_UTC"):
            holders=self.attached(self.vol)
            target=self.own("target")
            require(not holders or target and holders==[target["Id"]],"foreign target attached")
        if self.s.get("TARGET_SYSTEM_ID"):
            require(self.layout!="absent" and self.control(True)==self.s["TARGET_SYSTEM_ID"],"target identifier mismatch")
        if self.mode=="upgrade" and not self.s.get("RELEASED_UTC"):
            free=int(self.offline(False,'df -PB1 /var/lib/postgresql/data | awk "END {print \\$4}"'))
            if self.layout!="absent":
                free=min(free,int(self.offline(True,"df -PB1 . | awk 'END {print $4}'")))
            require(free>=self.args.min_free_bytes and shutil.disk_usage(self.work).free>=self.args.min_dump_free_bytes,
                    "insufficient space")
            if self.running:
                self.preflight(self.running)
        if not self.s:
            self.fresh()

    @staticmethod
    def config_hash(old,new):
        return "sha256:"+hashlib.sha256(json.dumps([old,new],sort_keys=True).encode()).hexdigest()

    def bindings_match(self):
        return (sha(NEW)==self.s["NEW_COMPOSE_SHA256"] and
                sha(self.previous)==self.s["PREVIOUS_COMPOSE_SHA256"] and
                sha(".env")==self.s["ENV_SHA256"] and
                self.config_hash(self.config(True),self.config(False))==self.s["RESOLVED_SHA256"])

    def fresh(self):
        self.run=Path("/proc/sys/kernel/random/uuid").read_text().strip().replace("-","")
        predecessor={}
        if self.stage in ("stale","returned"):
            predecessor=dict(PREDECESSOR_RUN=self.s["RUN_ID"],PREDECESSOR_OID=self.s["TARGET_OID"],
                             PREDECESSOR_STAGE=self.stage,
                             PREDECESSOR_UTC=self.s["RETURNED_UTC"] if self.stage=="returned" else self.mark_time)
        target_id=self.s.get("TARGET_SYSTEM_ID")
        self.s={**self.bind,**self.record,**predecessor}
        if target_id:
            self.s["TARGET_SYSTEM_ID"]=target_id
        self.commit(files={"previous.yml":previous_bytes(self.previous)},fresh=True,
                    RUN_ID=self.run,TARGET="restore_"+self.run,PREVIOUS="previous_"+self.run,DUMP=self.dump.name)
        self.dump.unlink(missing_ok=True)

    def volumes(self,key):
        return docker("volume","ls","-q","--filter","label=com.docker.compose.project="+self.project,
                      "--filter","label=com.docker.compose.volume="+key).splitlines()

    def volume(self,name,key):
        raw=docker("volume","inspect",name,optional=True)
        if not raw and key=="pgdata19":
            require(name not in self.volumes(key),"unreadable target volume")
            return False
        require(raw,"legacy volume unavailable")
        info=json.loads(raw)[0]
        labels=info.get("Labels") or {}
        require(info["Name"]==name and labels.get("com.docker.compose.project")==self.project and
                labels.get("com.docker.compose.volume")==key,"foreign volume labels")
        return True

    def services(self,service=None):
        args=["--filter","label=com.docker.compose.project="+self.project]
        if service:
            args+=["--filter","label=com.docker.compose.service="+service]
        return docker("ps","-q",*args).splitlines()

    def attached(self,vol):
        return docker("ps","-q","--no-trunc","--filter","volume="+vol).splitlines()

    def info(self,name):
        text=docker("inspect",name,optional=True)
        return json.loads(text)[0] if text else None

    def own(self,role,*,target_uid=1999):
        obj=self.info(self.names[role])
        if obj:
            value={"legacy":self.legacy,"target":self.vol}.get(role,self.project)
            image={"legacy":self.pg17,"target":self.pg19}.get(role,self.app)
            require(obj["Config"]["Labels"].get(LABEL+role)==value and obj["Image"]==self.image(image),
                    "foreign "+role+" container")
            if role in ("target","legacy"):
                mount=PG+("/data" if role=="legacy" else "")
                data=mount if role=="legacy" else PG+"/19/docker"
                env=obj["Config"].get("Env") or []
                mounts=obj["Mounts"]
                require(obj["HostConfig"]["NetworkMode"]=="none" and len(mounts)==1
                        and mounts[0].get("Type")=="volume" and mounts[0].get("Name")==value
                        and mounts[0].get("Destination")==mount and mounts[0].get("RW") is True
                        and [x for x in env if x.startswith("PGDATA=")]==["PGDATA="+data],
                        "wrong maintenance mount, PGDATA or network")
                uid=999 if role=="legacy" else target_uid
                require(obj["Config"].get("User")==f"{uid}:{uid}","wrong maintenance user")
        return obj

    def remove(self,role,*,target_uid=1999):
        obj=self.own(role,target_uid=target_uid)
        if obj:
            oversize=None
            if obj["State"]["Running"]:
                if role=="legacy":
                    try:
                        self.source_size(self.source)
                    except Oversize as exc:
                        # The running Compose source is never stopped on this
                        # path. Close only the exclusive, bound maintenance hold.
                        require(self.attached(self.legacy)==self.legacy_labels()==[obj["Id"]],
                                "oversized source: maintenance holder changed; no container stopped")
                        oversize=exc
                docker("stop",obj["Id"])
            docker("rm",obj["Id"])
            # D13 limits admission. A return validated against the returned
            # marker must be able to finish step 3, including leftover cleanup.
            if oversize and not (self.mode=="return-to-17" and self.stage=="returned"
                                 and self.s.get("RETURN_STEP")=="2"):
                raise oversize
        return bool(obj)

    def offline(self,target,command,writeable=False):
        vol=self.vol if target else self.legacy
        path=PG if target else PG+"/data"
        return self.once("--network","none","--user","0:0" if target else "999:999",
                      "-v",vol+":"+path+("" if writeable else ":ro"),
                      self.pg19 if target else self.pg17,"sh","-ec","cd "+path+"; "+command)

    def control(self,target=False,online=False):
        command="cat PG_VERSION; LC_ALL=C pg_controldata ."
        if online:
            out=docker("exec",self.source,"sh","-ec","cd /var/lib/postgresql/data; "+command)
        else:
            out=self.offline(target,("cd 19/docker; " if target else "")+command)
        major,*lines=out.splitlines()
        require(major==("19" if target else "17"),"expected PostgreSQL "+("19" if target else "17"))
        fields={k:v.strip() for k,v in (line.split(":",1) for line in lines if ":" in line)}
        identifier=fields["Database system identifier"]
        require(identifier.isdigit(),"invalid cluster identifier")
        if target:
            return identifier
        require(online or self.running or fields["Database cluster state"]=="shut down","source not shut down")
        return dict(LEGACY_SYSTEM_ID=identifier,LEGACY_REDO=fields["Latest checkpoint's REDO location"],
                    LEGACY_CHECKPOINT=fields["Time of latest checkpoint"].encode().hex())

    def ownership(self):
        if not self.volume(self.vol,"pgdata19"):
            return "absent"
        return self.offline(True,"""
test ! -L 19 && test ! -L 19/docker || exit 1
if [ ! -e 19/docker ]; then
  test -z "$(find . -mindepth 1 ! -path ./19 -print -quit)"
  echo empty; exit
fi
test "$(cat 19/docker/PG_VERSION)" = 19
owner=$(stat -c %u 19/docker)
if [ -n "$(find 19/docker \\( ! -uid "$owner" -o ! -gid "$owner" \\) -print -quit)" ]; then owner=mixed; fi
test "$(stat -c %u 19)" = "$(stat -c %g 19)"
echo "$(stat -c %u:%a 19) $owner"
""")
    def sql(self,name,db,query):
        return docker("exec",name,"psql","-XqAt","-v","ON_ERROR_STOP=1","-U",self.user,"-d",db,"-c",query)

    def admin(self,q):
        return self.sql(self.target,"postgres",q)

    def source_size(self,name):
        sid,major,standard,size=self.sql(name,self.db,"SELECT system_identifier,current_setting('server_version_num'),"
            "current_setting('standard_conforming_strings'),pg_database_size(current_database()) FROM pg_control_system()").split("|")
        expected=self.s.get("LEGACY_SYSTEM_ID") or getattr(self,"record",{}).get("LEGACY_SYSTEM_ID")
        require((not expected or sid==expected) and int(major)//10000==17,"source identifier or major")
        require(standard=="on","standard_conforming_strings is off")
        if int(size)>LIMIT:
            raise Oversize("source exceeds 5 GiB pg_database_size; use manual backup and restore")

    def preflight(self,name):
        self.source_size(name)
        require(self.sql(name,self.db,"SELECT count(*) FROM public.jobs WHERE status IN ('queued','running')")=="0","active jobs")
        installed=self.extensions(name,self.db)
        require(set(installed)<={"pg_trgm","unaccent","vector","plpgsql"},"unsupported extensions")
        offered=self.once("--network","none",self.pg19,"sh","-ec",
                       'cd "$(pg_config --sharedir)/extension"; ls *.control | sed "s/\\.control$//"').splitlines()
        require(set(installed)<=set(offered),"missing extension on 19")
        if name==self.source:
            self.exclusive(name,self.db)

    def exclusive(self,name,db):
        require(self.sql(name,db,"SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() "
                         "AND pid<>pg_backend_pid() AND backend_type='client backend'")=="0","foreign backend")

    def extensions(self,name,db):
        return dict(x.split("|") for x in self.sql(name,db,
            "SELECT extname,extversion FROM pg_extension ORDER BY extname").splitlines())

    def ready(self,name):
        for _ in range(90):
            if docker("exec",name,"pg_isready","-h","127.0.0.1","-q","-U",self.user,"-d","postgres",optional=True) is not None:
                return
            time.sleep(1)
        raise Refusal("server not ready")

    def legacy_labels(self):
        return docker("ps","-q","--no-trunc","--filter","label="+LABEL+"legacy="+self.legacy).splitlines()

    def hold(self):
        require(not self.legacy_labels(),"duplicate legacy label")
        require(not self.attached(self.legacy),"source attached")
        self.no_pid(False)
        docker("run","-d","--name",self.source,"--network","none","--label",LABEL+"legacy="+self.legacy,
               "--user","999:999","-v",self.legacy+":"+PG+"/data",self.pg17)
        self.held=True
        require(self.own("legacy"),"legacy not running")
        self.ready(self.source)
        sid,version=self.sql(self.source,"postgres","SELECT system_identifier,current_setting('server_version_num') "
                         "FROM pg_control_system()").split("|")
        require(sid==self.s["LEGACY_SYSTEM_ID"] and int(version)//10000==17,"legacy identifier or major")

    def close_source(self):
        self.remove("legacy")
        self.held=False
        self.record=self.control()
        require(self.record["LEGACY_SYSTEM_ID"]==self.s["LEGACY_SYSTEM_ID"],"legacy identifier")
        # Never move an accepted dump's reference on cleanup. A shutdown
        # checkpoint that cannot be distinguished from fresh writes fails closed.
        if self.stage=="promoted" and not self.unchanged():
            self.stale()

    def quiesce(self):
        if self.dump.exists() and self.s.get("DUMP_SHA256"):
            require(sha(self.dump)==self.s["DUMP_SHA256"],"changed dump")
            if not self.running and self.unchanged():
                return
            print("03-dump: discarded")
        # Replacing a dump invalidates M even if the revision is unchanged.
        # Persist that decision before a leftover server can advance REDO.
        for key in ("DUMP_SHA256","DUMP_REDO","DUMP_CHECKPOINT","TARGET_MIGRATED_SHA256","REVISION_MIGRATED"):
            self.s.pop(key,None)
        self.commit()
        if self.running:
            self.source_size(self.running)
            self.compose(True,"stop")
            self.running=None
        require(not self.services() and not self.attached(self.legacy),"source still attached")
        self.record=self.control()
        require(self.record["LEGACY_SYSTEM_ID"]==self.s["LEGACY_SYSTEM_ID"],"legacy identifier")
        self.hold()
        try:
            self.preflight(self.source)
        except Oversize:
            self.remove("legacy")
            raise
        self.sql(self.source,"postgres",f'ALTER DATABASE "{self.db}" SET default_transaction_read_only = on')
        holder=self.own("legacy")
        require(holder and self.attached(self.legacy)==self.legacy_labels()==[holder["Id"]],
                "legacy holder changed before dump")
        target=self.own("target")
        require(self.attached(self.vol)==([target["Id"]] if target and target["State"]["Running"] else []),
                "target holder changed before dump")
        part=self.work/"narrare.dump.partial"
        with part.open("wb") as stream:
            docker("exec",self.source,"pg_dump","--format=custom","--no-owner","-U",self.user,"-d",self.db,output=stream)
        with part.open("rb") as stream:
            toc=self.once("-i","--network","none",self.pg19,"pg_restore","--list",data=stream)+"\n"
        source=self.fingerprint(self.source,self.db)
        self.inventory(toc,source,self.expected_objects(source))
        self.close_source()
        os.replace(part,self.dump)
        self.commit(files={"reference.list":toc,"source.txt":source},
                    DUMP_SHA256=sha(self.dump),DUMP_REDO=self.record["LEGACY_REDO"],
                    DUMP_CHECKPOINT=self.record["LEGACY_CHECKPOINT"],**self.record)
        inject("dump")

    def expected_objects(self,source):
        # Obtain identities independently, under the exclusive source hold.
        # pg_dump qualifies user-defined function argument types.
        entries=set()
        for row in source.splitlines():
            kind,*fields=row.split("|")
            if kind=="table":
                for tag in ("TABLE","TABLE DATA"):
                    entries.add(f"{tag} public {fields[0]} {self.user}")
            elif kind=="sequence":
                for tag in ("SEQUENCE","SEQUENCE SET"):
                    entries.add(f"{tag} public {fields[0]} {self.user}")
            elif kind=="extension" and fields[0]!="plpgsql":
                entries.update(("EXTENSION - "+fields[0],"COMMENT - EXTENSION "+fields[0]))
            elif kind=="owner" and fields[3]:
                tag="SEQUENCE" if fields[1]=="S" else "TABLE"
                entries.add(f"ACL public {tag} {fields[0]} {self.user}")
            elif kind=="constraint" and fields[2] in ("p","u","x","f"):
                tag="FK CONSTRAINT" if fields[2]=="f" else "CONSTRAINT"
                entries.add(f"{tag} public {fields[0]} {fields[1]} {self.user}")
        query="""SET search_path=pg_catalog;
        SELECT 'ACL public FUNCTION '||p.proname||'('||oidvectortypes(p.proargtypes)||') '||pg_get_userbyid(p.proowner)
        FROM pg_proc p JOIN pg_depend d ON d.objid=p.oid AND d.classid='pg_proc'::regclass
        AND d.refclassid='pg_extension'::regclass AND d.deptype='e'
        WHERE pronamespace='public'::regnamespace AND proacl IS NOT NULL
        UNION ALL SELECT 'ACL - SCHEMA public pg_database_owner'
        FROM pg_namespace WHERE nspname='public' AND EXISTS (
          SELECT FROM aclexplode(nspacl) WHERE grantee NOT IN (0,nspowner))
        UNION ALL SELECT 'DEFAULT ACL public DEFAULT PRIVILEGES FOR '||
           CASE defaclobjtype WHEN 'r' THEN 'TABLES' WHEN 'S' THEN 'SEQUENCES' WHEN 'f' THEN 'FUNCTIONS' END||
           ' '||pg_get_userbyid(defaclrole) FROM pg_default_acl WHERE defaclnamespace='public'::regnamespace
        UNION ALL SELECT 'INDEX public '||i.relname||' '||pg_get_userbyid(i.relowner)
        FROM pg_class i WHERE relkind='i' AND relnamespace='public'::regnamespace AND NOT EXISTS
          (SELECT FROM pg_constraint WHERE conindid=i.oid AND contype IN ('p','u','x'))
        UNION ALL SELECT 'SEQUENCE OWNED BY public '||s.relname||' '||pg_get_userbyid(s.relowner)
        FROM pg_class s JOIN pg_depend d ON d.objid=s.oid AND d.classid='pg_class'::regclass
        AND d.deptype='a' WHERE s.relkind='S' AND s.relnamespace='public'::regnamespace
        UNION ALL SELECT 'DEFAULT public '||c.relname||' '||a.attname||' '||pg_get_userbyid(c.relowner)
        FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
        WHERE c.relnamespace='public'::regnamespace AND pg_get_serial_sequence(
          format('public.%I',c.relname),a.attname) IS NOT NULL AND a.attidentity='' AND a.attnum>0 AND NOT a.attisdropped"""
        entries.update(self.sql(self.source,self.db,query).splitlines())
        return entries

    def inventory(self,toc,source,reference):
        filter_toc(toc,toc)
        actual=[l.split(" ",3)[3].strip() for l in toc.splitlines() if l and not l.startswith(";")]
        require(len(actual)==len(reference) and set(actual)==reference,"unexpected archive object")
    def no_pid(self,target):
        path=("19/docker/" if target else "")+"postmaster.pid"
        try:
            self.offline(target,"test ! -e "+path+" && test ! -L "+path)
        except Refusal as exc:
            raise Refusal("postmaster.pid present or offline inspection failed") from exc

    def check_offline(self):
        require(not self.attached(self.vol),"target attached")
        self.no_pid(True)

    def transfer(self,command):
        self.check_offline()
        self.offline(True,"test ! -e 19/docker/postmaster.pid; test ! -L 19/docker/postmaster.pid; "+command,True)

    def clear_inspector(self):
        obj=self.info(self.target)
        if not obj or LABEL+"inspection" not in obj["Config"]["Labels"]:
            return
        # Status does not remove a holder, and no decision mode can adopt an
        # inspection. Require the admission run, exact container configuration,
        # expected on-disk owners and exclusive access before stopping by ID.
        require(self.mode=="upgrade" and self.s and not self.s.get("TARGET_OID")
                and not self.s.get("RELEASED_UTC") and not self.s.get("PROMOTED_UTC")
                and obj["Config"]["Labels"][LABEL+"inspection"]==self.run
                and obj["HostConfig"]["RestartPolicy"]["Name"]=="no",
                "unbound target inspection container")
        uid=999 if obj["Config"]["User"]=="999:999" else 1999
        inspector=self.own("target",target_uid=uid)
        require(inspector and inspector["Id"]==obj["Id"],"target inspection holder changed")
        layout=self.ownership()
        require((uid==999 and re.fullmatch(r"999:[0-7]+ 999",layout)
                 or uid==1999 and layout=="1999:700 1999")
                and ("TARGET_SYSTEM_ID" not in self.s or self.control(True)==self.s["TARGET_SYSTEM_ID"]),
                "target inspection ownership or identity mismatch")
        running=inspector["State"]["Running"]
        require(self.attached(self.vol)==([obj["Id"]] if running else []),"foreign target attached")
        if running:
            docker("stop",obj["Id"])
        docker("rm",obj["Id"])

    def launch(self,uid,inspection=False):
        current=self.own("target",target_uid=uid)
        if not current:
            self.check_offline()
            write(self.work/"postgres.env",f"POSTGRES_USER={self.user}\nPOSTGRES_DB={self.db}\nPOSTGRES_PASSWORD={self.cfg['PASSWORD']}\n")
            label=("--label",LABEL+"inspection="+self.run) if inspection else ()
            docker("run","-d","--name",self.target,"--network","none","--restart","no" if inspection else "unless-stopped",*label,
                   "--user",f"{uid}:{uid}","--label",LABEL+"target="+self.vol,"--env-file",str(self.work/"postgres.env"),
                   "-v",self.vol+":"+PG,self.pg19)
        elif not current["State"]["Running"]:
            self.check_offline()
            docker("start",self.target)
        require(self.own("target",target_uid=uid),"target absent")
        self.ready(self.target)
        sid,version=self.admin("SELECT system_identifier,current_setting('server_version_num') FROM pg_control_system()").split("|")
        require(sid.isdigit() and int(version)//10000==19,"wrong target major")
        require(self.s.get("TARGET_SYSTEM_ID",sid)==sid,"target identifier")
        self.read_catalog()
        return sid

    def read_catalog(self):
        rows=self.admin("SELECT datname,coalesce(shobj_description(oid,'pg_database'),''),pg_get_userbyid(datdba),oid "
                        "FROM pg_database WHERE datname NOT IN ('postgres','template0','template1')")
        self.catalog={}
        for row in rows.splitlines():
            name,marker,owner,oid=row.split("|")
            require(re.fullmatch(IDENT,name) and owner==self.user and oid.isdigit(),"foreign database owner")
            self.catalog[name]=(marker,oid)
        self.mark=self.catalog.get(self.db,("",None))[0]
        self.stage=""
        if self.mark:
            require(self.mark.startswith(PREFIX),"foreign database marker")
            fields=self.mark[len(PREFIX):].split()
            require(len(fields)==3 and re.fullmatch(ID,fields[1]) and re.fullmatch(UTC,fields[2]),"foreign marker")
            self.stage,self.mark_run,self.mark_time=fields
            require(self.stage in ("released","returned","promoted","stale"),"foreign marker")

    def empty(self,db):
        return self.sql(self.target,db,"SELECT count(*) FROM pg_namespace n WHERE "
             "n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND (n.nspname<>'public' OR "
             "EXISTS (SELECT FROM pg_type WHERE typnamespace=n.oid) OR "
             "EXISTS (SELECT FROM pg_depend WHERE refclassid='pg_namespace'::regclass AND refobjid=n.oid) OR "
             "EXISTS (SELECT FROM pg_class WHERE relnamespace=n.oid) OR EXISTS (SELECT FROM pg_proc WHERE pronamespace=n.oid))")=="0"

    def inspect_empty(self,uid):
        try:
            sid=self.launch(uid,True)
            require(self.stage!="released","released target")
            require(not self.mark and set(self.catalog)<={self.db} and
                    (not self.catalog or self.empty(self.db)) and
                    self.admin("SELECT count(*) FROM pg_roles WHERE rolname !~ '^pg_' AND rolname<>current_user")=="0",
                    "target not empty")
            return sid
        finally:
            self.remove("target",target_uid=uid)

    def check_predecessor(self):
        require(self.mode=="upgrade" and self.stage in ("stale","returned") and
                self.s.get("PREDECESSOR_RUN")==self.mark_run,"catalog run mismatch")
        require(self.s["PREDECESSOR_STAGE"]==self.stage and self.s["PREDECESSOR_UTC"]==self.mark_time
                and self.catalog[self.db][1]==self.s["PREDECESSOR_OID"],"predecessor binding mismatch")

    def validate_release(self):
        require(self.mark==PREFIX+"released "+self.run+" "+self.mark_time,"release marker mismatch")
        require(self.s.get("PROMOTED_UTC") and self.s.get("TARGET_OID") and not self.s.get("RETURN_STEP"),
                "missing or contradictory promotion evidence")
        require(self.catalog[self.db][1]==self.s["TARGET_OID"],"released database OID mismatch")

    def probe(self):
        if self.s.get("RELEASED_UTC"):
            self.stage="released"
            return
        if self.s.get("RETURN_STEP"):
            require(self.layout=="1999:700 1999","unclear return identity")
            self.launch(1999)
            require(self.stage!="released","already released")
            require(self.stage=="returned" and self.mark_run==self.run and
                    self.mark_time==self.s["RETURNED_UTC"] and self.catalog[self.db][1]==self.s["TARGET_OID"],
                    "return marker mismatch")
            if self.s["RETURN_STEP"]!="1":
                self.remove("target")
            return
        if self.layout=="1999:700 1999" and self.s.get("TARGET_SYSTEM_ID"):
            if self.s.get("ADMISSION_PENDING"):
                self.inspect_empty(1999)
                self.s.pop("ADMISSION_PENDING")
                self.commit()
            self.launch(1999)
            require(self.stage or not self.s.get("PROMOTED_UTC"),"missing promotion marker")
            if self.stage=="released":
                self.validate_release()
            if self.stage in ("promoted","stale","returned") and self.mark_run==self.run:
                require(self.catalog[self.db][1]==self.s.get("TARGET_OID"),"promoted database OID mismatch")
            if self.stage=="promoted":
                require(self.mark_run!=self.run or self.s.get("PROMOTED_UTC",self.mark_time)==self.mark_time,"promotion marker mismatch")
                if self.mark_run==self.run and not self.s.get("PROMOTED_UTC"):
                    self.commit(PROMOTED_UTC=self.mark_time)
            if self.stage and self.mark_run!=self.run:
                self.check_predecessor()
            elif self.stage=="returned":
                require(self.mode=="return-to-17" and self.s.get("PROMOTED_UTC"),"missing return step")
        elif self.mode=="upgrade":
            if self.layout in ("1999:700 mixed","1999:700 999"):
                require(self.pending_admission(),"missing current admission evidence")
        else:
            raise Refusal("unclear target identity or missing release evidence")

    def pending_admission(self):
        return (self.s.get("ADMISSION_PENDING")=="1" and self.s.get("TARGET_ADMITTED")
                and self.s.get("TARGET_SYSTEM_ID") and not self.s.get("PROMOTED_UTC")
                and not self.s.get("RELEASED_UTC") and not self.s.get("TARGET_OID"))

    def switch(self):
        if self.layout=="absent":
            docker("volume","create","--label","com.docker.compose.project="+self.project,
                   "--label","com.docker.compose.volume=pgdata19",self.vol)
            require(self.volume(self.vol,"pgdata19"),"target labels")
            self.layout=self.ownership()
        if self.layout=="empty":
            self.transfer("mkdir -p 19; chmod 0700 19; chown 1999:1999 19; test \"$(stat --format=%u:%g:%a 19)\" = 1999:1999:700")
        elif self.layout.startswith("999:") and self.layout.endswith(" 999"):
            sid=self.inspect_empty(999)
            self.commit(TARGET_SYSTEM_ID=sid,TARGET_ADMITTED=stamp(),ADMISSION_PENDING=1)
            inject("admission-record")
            self.transfer("chmod 0700 19; chown 1999:1999 19")
            inject("admission-parent")
            self.layout=self.ownership()
        if self.layout in ("1999:700 mixed","1999:700 999"):
            require(self.pending_admission() and
                    self.control(True)==self.s["TARGET_SYSTEM_ID"],"missing current admission evidence")
            self.transfer("chown -R 1999:1999 19/docker")
            require(self.ownership()=="1999:700 1999","admission ownership")
            self.inspect_empty(1999)
            self.s.pop("ADMISSION_PENDING",None)
        elif self.layout=="1999:700 1999":
            if not self.s.get("TARGET_SYSTEM_ID"):
                self.inspect_empty(1999)
        else:
            require(self.layout=="empty","unclear admission identity")
        sid=self.launch(1999)
        require(self.ownership()=="1999:700 1999","target ownership")
        self.commit(TARGET_SYSTEM_ID=sid)
        for name,(marker,_) in self.catalog.items():
            if name==self.db:
                if self.stage in ("returned","stale") and self.mark_run!=self.run:
                    self.check_predecessor()
                    abandoned="abandoned_"+self.mark_run
                    self.admin(f'ALTER DATABASE "{name}" RENAME TO "{abandoned}"; '+self.comment(abandoned,"abandoned "+self.mark_run+" "+stamp()))
                else:
                    require(not marker and self.empty(name),"foreign or released target")
            elif name==self.s["TARGET"]:
                require(not marker and self.empty(name) or self.scratch_marker(marker),"foreign scratch")
            else:
                kind,_,rid=name.partition("_")
                require(re.fullmatch(ID,rid) and (
                    kind=="previous" and marker==PREFIX+"previous "+rid or
                    kind=="abandoned" and re.fullmatch(PREFIX+"abandoned "+rid+" "+UTC,marker) or
                    kind=="restore" and self.scratch_marker(marker,rid)),"foreign database")
        self.read_catalog()

    def comment(self,db,text):
        return f'COMMENT ON DATABASE "{db}" IS \'{PREFIX}{text}\''

    def scratch_marker(self,marker,rid=None):
        rid=rid or self.run
        return re.fullmatch(re.escape(PREFIX)+rf"(?:(?:scratch|restored) {rid}|(?:migrating|discarded) {rid} {UTC}|migrated {rid} \w+→\w+)",marker)
    def fingerprint(self,name,db):
        def query(q):
            return self.sql(name,db,SETTINGS+q)
        result=["locale|"+query("SELECT pg_encoding_to_char(encoding),datcollate,datctype FROM pg_database WHERE datname=current_database()"),
                "revision|"+query("SELECT version_num FROM public.alembic_version")]
        for entry in query("SELECT relkind,relname FROM pg_class WHERE relnamespace='public'::regnamespace "
                           "AND relkind IN ('r','p','S') ORDER BY relname COLLATE \"C\"").splitlines():
            kind,table=entry.split("|")
            require(re.fullmatch(IDENT,table),"unsupported relation name")
            relation='public."'+table+'"'
            if kind=="S":
                result.append("sequence|"+table+"|"+query("SELECT last_value,is_called FROM "+relation))
                continue
            count=query("SELECT count(*) FROM "+relation)
            copy=SETTINGS+f"COPY (SELECT migration_row::text FROM {relation} AS migration_row ORDER BY migration_row::text) TO STDOUT"
            with subprocess.Popen(["docker","exec",name,"psql","-XqAt","-v","ON_ERROR_STOP=1","-U",self.user,
                                   "-d",db,"-c",copy],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as reader:
                digest=hashlib.sha256()
                for block in iter(lambda:reader.stdout.read(1024*1024),b""):
                    digest.update(block)
                require(reader.wait()==0,"fingerprint COPY failed")
            result.append(f"table|{table}|{count}|{digest.hexdigest()}")
        queries={
          "column":"""SELECT attrelid::regclass,attname,attnotnull,format_type(atttypid,atttypmod)
                      FROM pg_attribute JOIN pg_class ON attrelid=pg_class.oid
                      WHERE relnamespace='public'::regnamespace AND relkind IN ('r','p')
                      AND attnum>0 AND NOT attisdropped ORDER BY relname COLLATE "C",attnum""",
          "constraint":"""SELECT conrelid::regclass,conname,contype,convalidated,
                         coalesce((to_jsonb(c)->>'conenforced')::boolean,true),pg_get_constraintdef(oid)
                         FROM pg_constraint c WHERE connamespace='public'::regnamespace AND contype<>'n'
                         ORDER BY conrelid::regclass::text COLLATE "C",conname COLLATE "C" """,
          "index":"""SELECT indexname,indexdef FROM pg_indexes WHERE schemaname='public' ORDER BY indexname COLLATE "C" """,
          "owner":"""SELECT relname,relkind,pg_get_userbyid(relowner),relacl FROM pg_class
                     WHERE relnamespace='public'::regnamespace ORDER BY relname COLLATE "C" """,
          "jobs":"SELECT status,count(*) FROM public.jobs GROUP BY status ORDER BY status",
          "scene":"""SELECT chapter_id,id,encode(convert_to(body,'UTF8'),'hex') FROM public.scenes WHERE chapter_id=(
                     SELECT chapter_id FROM public.scenes GROUP BY chapter_id ORDER BY count(*) DESC,chapter_id LIMIT 1)
                     ORDER BY position,id""",
        }
        for key,q in queries.items():
            result.extend(key+"|"+line for line in query(q).splitlines())
        for ext,version in self.extensions(name,db).items():
            result.append("extension|"+ext+"|"+version)
        return "\n".join(result)+"\n"

    def compare(self,source,target):
        def split(text):
            ext={}
            lines=[]
            for row in text.splitlines():
                if row.startswith("extension|"):
                    _,name,v=row.split("|")
                    ext[name]=tuple(map(int,v.split(".")))
                else:
                    lines.append(row)
            return lines,ext
        a,e=split(source)
        b,f=split(target)
        if e.keys()!=f.keys() or any(f[k]<v for k,v in e.items()):
            return "extension"
        if equivalent(a,b):
            return ""
        return next((x.partition("|")[0] for x,y in zip(a,b) if not equivalent([x],[y])),"inventory")

    def runtime_grants(self,source):
        # --no-acl is mandatory: the runtime login may not exist yet. Only
        # replay the standard application grants; raw relacl must then match.
        role=self.cfg["RUNTIME"]
        grants=[]
        for line in source.splitlines():
            if not line.startswith("owner|"):
                continue
            _,table,kind,owner,acl=line.split("|")
            if not acl:
                continue
            require(owner==self.user and re.fullmatch(IDENT,table) and kind in ("r","p","S"),
                    "unsupported source ACL")
            privileges="USAGE, SELECT ON SEQUENCE" if kind=="S" else (
                "SELECT ON TABLE" if table=="alembic_version" else "SELECT, INSERT, UPDATE, DELETE ON TABLE")
            grants.append(f'GRANT {privileges} public."{table}" TO "{role}"')
        if grants:
            if self.admin(f"SELECT count(*) FROM pg_roles WHERE rolname='{role}'")=="0":
                self.admin(f'CREATE ROLE "{role}" NOLOGIN')
            self.sql(self.target,self.s["TARGET"],"; ".join(grants))

    def decrypt(self,db):
        write(self.work/"recovery.env","NARRE_SECRET_KEY="+self.key+"\n")
        rows=self.sql(self.target,db,"SELECT api_key FROM public.llm_providers WHERE api_key<>'' "
                      "UNION ALL SELECT api_key FROM public.embedding_profiles WHERE api_key<>''")
        ok=self.once("--network","none","-i","--env-file",str(self.work/"recovery.env"),
                  self.app,".venv/bin/python","-c",
                  "import os,sys\nfrom cryptography.fernet import Fernet\n"
                  "f=Fernet(os.environ['NARRE_SECRET_KEY'].encode())\nfor line in sys.stdin: f.decrypt(line.strip().encode())",
                  data=rows.encode(),optional=True)
        require(ok is not None,"provider key decryption failed")

    def stop_restore(self,db):
        self.admin(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='{db}'")
        require(docker("exec",self.target,"sh","-ec",
                       'for file in /proc/[0-9]*/comm; do '
                       'if read -r name < "$file" && [ "$name" = pg_restore ]; then exit 1; fi; done',
                       optional=True) is not None,"existing restore process")

    def restore(self):
        db=self.s["TARGET"]
        source=(self.work/"source.txt").read_text()
        marker,oid=self.catalog.get(db,(None,None))
        migrated=self.work/"target-migrated.txt"
        if (marker==PREFIX+f"migrated {self.run} "+self.s.get("REVISION_RESTORED","")+"→"+self.s.get("REVISION_MIGRATED","")
            and self.s.get("TARGET_OID")==oid and migrated.exists() and sha(migrated)==self.s.get("TARGET_MIGRATED_SHA256")):
            return False
        for attempt in range(2):
            if marker is not None:
                self.stop_restore(db)
                if marker and marker!=PREFIX+"restored "+self.run:
                    require(self.scratch_marker(marker),"foreign scratch")
                    docker("exec",self.target,"dropdb","-U",self.user,db)
                    marker=None
            if marker is None:
                _,encoding,collate,ctype=source.splitlines()[0].split("|")
                docker("exec",self.target,"createdb","-U",self.user,"-T","template0","-E",encoding,
                       "--lc-collate="+collate,"--lc-ctype="+ctype,db)
                inject("createdb")
                marker=""
            if not marker:
                self.admin(self.comment(db,"scratch "+self.run))
                self.stop_restore(db)
                require(sha(self.dump)==self.s["DUMP_SHA256"],"dump changed")
                with self.dump.open("rb") as stream:
                    toc=docker("exec","-i",self.target,"pg_restore","--list",data=stream)+"\n"
                filtered=filter_toc(toc,(self.work/"reference.list").read_text())
                with self.dump.open("rb") as stream:
                    restore_archive(self.target,self.user,db,filtered,stream)
                self.runtime_grants(source)
                self.admin(self.comment(db,"restored "+self.run))
            if os.getenv("PG19_MUTATE_AFTER_RESTORE")=="1":
                self.sql(self.target,db,"CREATE TABLE public.pg19_mutation(id integer)")
            target=self.fingerprint(self.target,db)
            self.commit(files={"target.txt":target})
            difference=self.compare(source,target)
            if not difference:
                self.decrypt(db)
                return True
            if not attempt:
                marker=PREFIX+"discarded "+self.run+" "+stamp()
                self.admin(self.comment(db,marker[len(PREFIX):]))
        raise Refusal("fingerprint mismatch: "+difference)

    def participant(self,migration):
        role="migrate" if migration else "verify"
        prefix="MIG_" if migration else "APP_"
        db=self.s["TARGET"] if migration else self.db
        env={k[len(prefix):]:v for k,v in self.cfg.items() if k.startswith(prefix+"NARRE_")}
        for key in ("NARRE_MIGRATION_DATABASE_URL","NARRE_DATABASE_URL"):
            if key in env:
                env[key]=env[key].rsplit("/",1)[0]+"/"+db
        env.update(NARRE_DB_NAME=db,NARRE_MIGRATION_VERIFY=self.run)
        if not migration:
            env.update(NARRE_UPDATE_CHECK_URL="off",NARRE_REQUIRE_UNPRIVILEGED_RUNTIME="1")
        path=self.work/("migration.env" if migration else "verify.env")
        write(path,"".join(k+"="+v+"\n" for k,v in env.items()))
        args=["run","--rm" if migration else "-d","--network","container:"+self.target,
              "--name",self.names[role],"--label",LABEL+role+"="+self.project,"--env-file",str(path),
              "-v",self.cfg["BACKUPS"]+":/backups"]
        if migration and "GUARD" in self.cfg:
            args+=["-v",self.legacy+":/legacy-pgdata:ro"]
        if not migration:
            args+=["-v",self.cfg["MODELS"]+":/var/lib/narrare/models","-v",self.cfg["ARCHIVES"]+":/archives"]
        args.append(self.app)
        if migration:
            args+=[".venv/bin/python","-m","app.kernel.db.migrate"]
        require((self.once(*args[2:],optional=True) if migration else docker(*args,optional=True)) is not None,"migration failed" if migration else "verification failed")

    def migrate(self):
        db=self.s["TARGET"]
        self.read_catalog()
        restored=self.revision(db)
        self.commit(REVISION_RESTORED=restored,TARGET_OID=self.catalog[db][1])
        self.admin(self.comment(db,"migrating "+self.run+" "+stamp()))
        self.participant(True)
        text=self.fingerprint(self.target,db)
        revision=self.revision(db)
        require(text.splitlines()[1]=="revision|"+revision,"migration revision changed")
        self.commit(files={"target-migrated.txt":text},REVISION_MIGRATED=revision,
                    TARGET_MIGRATED_SHA256="sha256:"+hashlib.sha256(text.encode()).hexdigest())
        self.admin(self.comment(db,f"migrated {self.run} {restored}→{revision}"))
        if os.getenv("PG19_MUTATE_AFTER_MIGRATE")=="1":
            self.sql(self.target,db,"CREATE TABLE public.pg19_mutation(id integer)")

    def revision(self,db):
        revision=self.sql(self.target,db,"SELECT version_num FROM public.alembic_version")
        require(re.fullmatch(r"[a-zA-Z0-9_]+",revision),"invalid revision")
        return revision

    def promote(self):
        db=self.s["TARGET"]
        word=os.getenv("PROMOTE")
        if word is None:
            print("Type promote:",flush=True)
            word=os.fdopen(3).readline().strip()
        require(word=="promote","promotion word required")
        self.read_catalog()
        require(self.catalog.get(db,(None,))[0]==PREFIX+f"migrated {self.run} "+
                self.s["REVISION_RESTORED"]+"→"+self.s["REVISION_MIGRATED"],"migration marker changed")
        self.exclusive(self.target,db)
        obj=self.own("target")
        expected=self.work/"target-migrated.txt"
        if (not obj or not self.bindings_match() or self.attached(self.vol)!=[obj["Id"]] or self.attached(self.legacy)
            or self.services("app") or self.control(True)!=self.s["TARGET_SYSTEM_ID"]
            or self.catalog[db][1]!=self.s["TARGET_OID"] or self.revision(db)!=self.s["REVISION_MIGRATED"]
            or sha(expected)!=self.s["TARGET_MIGRATED_SHA256"] or self.fingerprint(self.target,db)!=expected.read_text()):
            self.admin(self.comment(db,"discarded "+self.run+" "+stamp()))
            raise Refusal("scratch or binding changed")
        statements=[f'ALTER DATABASE "{db}" SET default_transaction_read_only = on']
        if self.db in self.catalog:
            require(not self.mark and self.empty(self.db),"target changed")
            prev=self.s["PREVIOUS"]
            statements.extend([f'ALTER DATABASE "{self.db}" RENAME TO "{prev}"',self.comment(prev,"previous "+self.run)])
        at=stamp()
        statements.extend([f'ALTER DATABASE "{db}" RENAME TO "{self.db}"',self.comment(self.db,"promoted "+self.run+" "+at)])
        self.admin("; ".join(statements))
        inject("renamed")
        self.commit(PROMOTED_UTC=at)

    def sample(self,inside,old=False):
        rows=(self.work/"source.txt").read_text().splitlines()
        count=next(int(l.split("|")[2]) for l in rows if l.startswith("table|novels|"))
        scenes=[l.split("|")[1:] for l in rows if l.startswith("scene|")]
        program="""
import sys,json,time
from urllib.request import urlopen
def get(path):
    return urlopen(sys.argv[1]+'/api/'+path,timeout=4)
for _ in range(60):
    try:
        if get('ready').status==200:break
    except OSError:pass
    time.sleep(1)
else:raise SystemExit(1)
count,scenes=json.load(sys.stdin)
if len(json.load(get('writing/novels?include_archived=true')))!=count:raise SystemExit(1)
if scenes:
    actual=json.load(get('writing/chapters/'+scenes[0][0]+'/scenes'))
    if [[r['id'],r['body'].encode().hex()] for r in actual]!=[r[1:] for r in scenes]:raise SystemExit(1)
"""
        if inside:
            args=["exec","-i",self.names["verify"]]
            url="http://127.0.0.1:8000"
        else:
            cfg=self.config(old)
            args=["run","--rm","-i","--network","host",self.app]
            url="http://"+cfg.get("IP","127.0.0.1")+":"+cfg["PORT"]
        call=docker if inside else self.once
        call(*(args if inside else args[2:]),".venv/bin/python","-c",program,url,data=json.dumps([count,scenes]).encode())

    def report(self):
        return "".join(k+"="+self.s[k]+"\n" for k in ("RUN_ID","TARGET_SYSTEM_ID","REVISION_RESTORED","REVISION_MIGRATED"))

    def verify(self):
        self.participant(False)
        inject("verify-started")
        require(self.own("verify"),"verification image mismatch")
        try:
            self.sample(True)
            expected="target.txt" if self.s["REVISION_RESTORED"]==self.s["REVISION_MIGRATED"] else "target-migrated.txt"
            require(self.fingerprint(self.target,self.db)==(self.work/expected).read_text(),"verified database fingerprint changed")
        finally:
            self.remove("verify")
        self.commit(files={"report":self.report()})
        print("promoted, app verified, decision open: release or return-to-17")
    def unchanged(self):
        return not self.running and self.record=={
            "LEGACY_SYSTEM_ID":self.s.get("LEGACY_SYSTEM_ID"),
            "LEGACY_REDO":self.s.get("DUMP_REDO"),
            "LEGACY_CHECKPOINT":self.s.get("DUMP_CHECKPOINT"),
        }

    def stale(self,reason="source control record changed"):
        self.admin(self.comment(self.db,"stale "+self.run+" "+stamp()))
        raise Refusal(reason+"; user data changes are unverified; run upgrade again")

    def check_report(self):
        path=self.work/"report"
        require(path.is_file() and path.read_text()==self.report(),"missing or foreign verification report")
        if self.running:
            self.stale("source is running")
        if not self.unchanged():
            self.stale()

    def release(self):
        require(self.stage in ("released","promoted"),"cannot release "+(self.stage or "missing marker"))
        if self.stage=="promoted":
            self.check_report()
            self.hold()
            if self.control(online=True)!=self.record:
                self.stale()
            require(self.bindings_match() and self.attached(self.vol)==[self.own("target")["Id"]]
                    and self.attached(self.legacy)==[self.own("legacy")["Id"]] and not self.services("app"),
                    "release binding changed")
            self.exclusive(self.target,self.db)
            self.admin(f'ALTER DATABASE "{self.db}" RESET default_transaction_read_only; '+
                       self.comment(self.db,"released "+self.run+" "+stamp()))
            inject("release-commit")
            self.read_catalog()
        if not self.s.get("RELEASED_UTC"):
            self.validate_release()
            require((self.work/"report").read_text()==self.report(),"missing promotion report")
            self.commit(RELEASED_UTC=self.mark_time)
        if self.held:
            self.close_source()
        self.remove("target")
        layout=self.ownership()
        if layout!="999:700 999":
            require(layout in ("1999:700 1999","1999:700 mixed","1999:700 999"),"unknown handover ownership")
            self.transfer("chown -R 999:999 19/docker; test -z \"$(find 19/docker \\( ! -uid 999 -o ! -gid 999 \\) -print -quit)\"")
            inject("handover-cluster")
            self.transfer("chown 999:999 19")
            require(self.ownership()=="999:700 999","handover ownership")
        self.commit()
        self.start_stack(False)
        self.sample(False)

    def rollback(self):
        require(self.stage!="released","already released")
        require(self.stage in ("promoted","stale","returned"),"missing return marker")
        step=int(self.s.get("RETURN_STEP",0))
        if step==1:
            require(self.stage=="returned" and self.mark_time==self.s["RETURNED_UTC"],"return marker mismatch")
        if not step:
            if self.stage!="returned":
                self.admin(self.comment(self.db,"returned "+self.run+" "+stamp()))
                self.read_catalog()
            require(self.stage=="returned" and self.mark_run==self.run and
                    self.catalog[self.db][1]==self.s.get("TARGET_OID"),"return marker mismatch")
            self.commit(RETURNED_UTC=self.mark_time,RETURN_STEP=1)
            inject("returned")
        if step<2:
            self.remove("target")
            self.compose(False,"stop")
            self.commit(RETURN_STEP=2)
        if step<3:
            self.hold()
            self.sql(self.source,"postgres",f'ALTER DATABASE "{self.db}" RESET default_transaction_read_only')
            self.close_source()
            self.commit(RETURN_STEP=3)
        if step<4:
            self.start_stack(True)
            self.commit(RETURN_STEP=4)
        if step<5:
            self.sample(False,True)
            self.commit(RETURN_STEP=5)

    def show(self):
        require(not JOURNAL.exists(),"pending state publication")
        require(POINTER.exists(),"no run pointer")
        ptr=pairs(POINTER.read_text())
        self.run=ptr["RUN_ID"]
        self.project=ptr["PROJECT"]
        require(re.fullmatch(ID,self.run) and re.fullmatch(r"[a-z0-9][a-z0-9_-]*",self.project),"invalid pointer")
        require(ptr["WORK"]==str(self.work),"another work dir holds the run")
        self.evidence=Path(self.args.evidence_dir or ptr["EVIDENCE"]).resolve()
        present=self.state.is_file()
        if not present and not self.package.exists():
            # No authority to recover. A readable marker can still be reported
            # as an observation, explicitly without a verified state.
            self.target="narrare-pg19-target-"+self.project
            self.app=next((l.partition("=")[2].strip("'\"") for l in Path(".env").read_text().splitlines()
                           if l.startswith("NARRE_IMAGE=")),None)
            require(self.app,"missing NARRE_IMAGE")
            self.image(self.app)
            self.cfg=self.config(False)
            self.pg19=self.cfg["IMAGE"]
            self.user=self.cfg["USER"]
            self.db=self.cfg["DB"]
            self.vol=self.cfg["DATA"]
            require(self.cfg["PROJECT"]==self.project,"project mismatch")
            obj=self.info(self.target)
            require(obj and obj["State"]["Running"],"owners "+self.ownership()+" offline evidence missing")
            require(obj["Image"]==self.image(self.pg19) and obj["Config"]["Labels"].get(LABEL+"target")==self.vol,"unbound target")
            self.read_catalog()
        else:
            with tempfile.TemporaryDirectory() as tmp:
                self.preview=Path(tmp)/"preview"
                self.identify()
            obj=self.own("target")
            if not obj or not obj["State"]["Running"]:
                evidence="missing"
                if self.s.get("RELEASED_UTC"):
                    evidence=PREFIX+"released "+self.run+" "+self.s["RELEASED_UTC"]
                elif self.pending_admission():
                    evidence="admission "+self.run
                print("unclear: owners",self.layout,"offline evidence",evidence)
                return 1
            require(self.layout=="1999:700 1999" and obj["Config"]["User"]=="1999:1999","target ownership")
            sid,major=self.admin("SELECT system_identifier,current_setting('server_version_num') FROM pg_control_system()").split("|")
            require(self.s.get("TARGET_SYSTEM_ID")==sid and int(major)//10000==19,"target identifier")
            self.read_catalog()
            if self.stage=="released":
                self.validate_release()
            if self.s.get("PROMOTED_UTC"):
                require(self.mark,"missing promotion marker")
            if self.mark:
                require(self.catalog[self.db][1]==self.s.get("TARGET_OID"),"target OID mismatch")
                if self.stage=="promoted":
                    require(self.s.get("PROMOTED_UTC",self.mark_time)==self.mark_time,"promotion time mismatch")
            for key,stage in (("RETURNED_UTC","returned"),("RELEASED_UTC","released")):
                if key in self.s:
                    require(self.stage==stage and self.s[key]==self.mark_time,"catalog decision mismatch")
            if self.stage=="returned":
                require(self.s.get("RETURN_STEP"),"missing return step")
        require(not self.mark or self.mark_run==self.run,"catalog run mismatch")
        scratch,oid=self.catalog.get("restore_"+self.run,("",None))
        require(not scratch or self.scratch_marker(scratch),"foreign scratch marker")
        if scratch and self.s.get("TARGET_OID"):
            require(oid==self.s["TARGET_OID"],"scratch OID mismatch")
        print(self.mark or scratch or "no promotion marker",self.run,"state",
              "present" if present else "missing (package verified)" if self.s else "missing (unverified)")
        return 0

    def execute(self):
        require(min(self.args.min_free_bytes,self.args.min_dump_free_bytes)>=0,"negative free-space threshold")
        self.compose_floor()
        if self.status:
            return self.show()
        self.identify()
        self.probe()
        if self.held and self.stage!="released":
            if self.stage=="promoted":
                holder=self.own("legacy")
                if not (holder and holder["State"]["Running"] and self.attached(self.legacy)==[holder["Id"]]):
                    self.stale("exclusive source maintenance hold was lost")
                if not self.unchanged():
                    self.stale()
                self.exclusive(self.source,self.db)
                if self.control(online=True)!=self.record:
                    self.stale()
            self.close_source()
        if self.mode=="release":
            self.release()
        elif self.mode=="return-to-17":
            self.rollback()
        elif self.stage=="promoted":
            if (self.work/"report").exists():
                self.check_report()
                print(self.report())
            else:
                self.verify()
        else:
            require(self.stage!="released","already released")
            require(self.s.get("RETURN_STEP","5")=="5","return in progress")
            if self.stage in ("stale","returned") and getattr(self,"mark_run",self.run)==self.run:
                self.fresh()
            self.quiesce()
            self.switch()
            if self.restore():
                self.migrate()
            self.promote()
            self.verify()
        return 0

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("upgrade","release","return-to-17","status"))
    parser.add_argument("--work-dir",default="./pg19-upgrade")
    for option in ("evidence-dir","previous-compose","previous-image","app-image","legacy-volume"):
        parser.add_argument("--"+option)
    for option in ("min-free-bytes","min-dump-free-bytes"):
        parser.add_argument("--"+option,type=int,default=LIMIT)
    args=parser.parse_args()
    if args.mode=="upgrade" and not all((args.previous_compose,args.previous_image,args.app_image,args.evidence_dir)):
        parser.error("upgrade requires previous compose, previous image, app image and evidence dir")
    prefix="unclear: " if args.mode=="status" else "refused: "
    try:
        # Keep the descriptor open for the entire CLI invocation, including cleanup.
        lock=os.open(ROOT/".narrare-pg19-upgrade.lock",
                     os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        if not stat.S_ISREG(os.fstat(lock).st_mode):
            raise OSError()
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        print(prefix+"unsafe or held installation lock",file=sys.stderr)
        return 1
    def terminate(signum,frame):
        signal.signal(signal.SIGTERM,signal.SIG_IGN)
        raise Refusal("interrupted by SIGTERM")
    signal.signal(signal.SIGTERM,terminate)
    try:
        job=Upgrade(args)
        try:
            return job.execute()
        finally:
            if not job.status and getattr(job,"clean_allowed",False):
                job.clean()
    except Refusal as exc:
        print(prefix+str(exc).splitlines()[0],file=sys.stderr)
    except (OSError,ValueError,KeyError,IndexError,TypeError,StopIteration,AttributeError,RuntimeError,tarfile.TarError):
        print(prefix+"invalid state, package or configuration",file=sys.stderr)
    return 1

if __name__=="__main__":
    sys.exit(main())
PYTHON
