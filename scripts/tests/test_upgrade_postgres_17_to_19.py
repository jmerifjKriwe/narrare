"""Exercise the CLI against an isolated Docker command double, plus real restore probes."""

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import types
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

TOOL = Path(__file__).parents[1] / "upgrade_postgres_17_to_19.sh"
APP = "app@sha256:" + "a" * 64
OLD = "app@sha256:" + "b" * 64
LEG = "narrare-pg19-legacy-book"
TGT = "narrare-pg19-target-book"
PREFIX = "narrare-pg19-upgrade "
COMMENTS = [
    f"{i}; 0 0 COMMENT - EXTENSION {name} \n"
    for i, name in enumerate(("pg_trgm", "unaccent", "vector"), 1)
]


def module() -> types.ModuleType:
    assert TOOL.exists()
    mod = types.ModuleType("pg19")
    exec(  # noqa: S102 - the local script under test
        compile(
            TOOL.read_text().split("<<'PYTHON'\n")[1].split("\nPYTHON\n")[0], str(TOOL), "exec"
        ),
        mod.__dict__,
    )
    return mod


# Executed as a standalone command. Container/catalog state survives CLI restarts.
# Avoid thousands of Python startups in a full restart matrix. Only the fake
# executable talks to these private pipes; the real tool always runs as a CLI.
CLIENT = r"""#!/bin/bash
set -eu
input=
if [[ "$1" == start || ( "$1" == exec && "$*" == *"cat >"* ) ||
      ( "$1" == run && "$*" == *json.load* ) ]]; then
    IFS= read -r -d '' input || :
fi
printf '%s\0' "${NARRE_IMAGE-}" "$input" "$@" > request
{
    read -r rc
    while IFS= read -r line; do printf '%s\n' "$line"; done
} < response
exit "$rc"
"""
SERVER = r"""
import os, io, contextlib, ctypes, signal, sys, traceback
from pathlib import Path

# pytest-timeout may kill the worker before fixture teardown.
PR_SET_PDEATHSIG = 1
libc = ctypes.CDLL(None, use_errno=True)
if libc.prctl(PR_SET_PDEATHSIG, signal.SIGTERM, 0, 0, 0):
    raise OSError(ctypes.get_errno(), "prctl(PR_SET_PDEATHSIG)")
if os.getppid() != int(sys.argv[1]):
    raise SystemExit("test worker already exited")

code=compile(Path('../bin/reply.py').read_text(),'reply.py','exec')
while True:
    image,stdin,*args=Path('request').read_bytes().decode().split('\0')[:-1]
    result=io.StringIO()
    os.environ['NARRE_IMAGE']=image
    scope={'a':args,'stdin':stdin}
    with contextlib.redirect_stdout(result):
        try:
            exec(code,scope)
        except SystemExit as exc:
            rc=exc.code or 0
        except Exception:
            traceback.print_exc()
            rc=99
        finally:
            scope['done']()
    Path('response').write_text(str(rc)+'\n'+result.getvalue())
"""
FAKE = r'''#!/usr/bin/env python3
import json, sys, os, re, atexit
from pathlib import Path

import subprocess


def arg(k):
    return a[a.index(k) + 1]


def out(x=""):
    print(x if isinstance(x, str) else json.dumps(x))
    sys.exit()


d = Path("docker.json")
s = json.loads(d.read_text())
c = s["containers"]
case = s.get("case")
dbs = s["dbs"]


def done():
    d.write_text(json.dumps(s))



with open("log", "a") as f:
    print(" ".join(a).replace("\n", " "), file=f)
cmd = a[0]
if cmd == "image":
    out(a[2].split("@")[1])
if cmd == "compose":
    if "version" in a:
        out("2.25.0" if case=="oldcompose" else "2.30.0")
    if "config" in a:
        old = "old" in arg("-f")

        def mount(name, target):
            return dict(type="volume", source=name, target=target)

        v = "pgdata" if old else "pgdata19"
        src = "different" if case == "wrongmount" and old else v
        vols = [
            mount(k, "/var/lib/narrare/models" if k == "models" else "/" + k)
            for k in ("backups", "models", "archives")
        ]
        env = dict(
            NARRE_DB_USER="changed" if case=="changed-runtime" else "runtime",
            NARRE_DB_NAME="bad" if case == "db" else "book",
            NARRE_DB_PASSWORD="hidden",
            NARRE_DB_HOST="postgres",
            NARRE_DB_PORT="5432",
        )
        app = dict(
            image=os.environ["NARRE_IMAGE"],
            environment=dict(env, NARRE_SECRET_KEY="secret"),
            volumes=vols,
            ports=[dict(target=8000, published="8000")],
        )
        mig = dict(
            image=app["image"],
            environment=dict(
                env, NARRE_MIGRATION_DATABASE_URL="postgresql+asyncpg://admin:hidden@postgres/book"
            ),
            volumes=vols[:1],
        )
        if not old and case!="no-guard":
            mig["environment"]["NARRE_LEGACY_PGDATA"]="/legacy-pgdata"
            mig["volumes"].append(dict(mount("pgdata","/legacy-pgdata"),read_only=True))
        if case=="invalid-driver":
            mig["environment"]["NARRE_MIGRATION_DATABASE_URL"]="mysql://admin:hidden@postgres/book"
        if case=="wrong-login":
            mig["environment"]["NARRE_MIGRATION_DATABASE_URL"]="postgresql+asyncpg://admin:x@postgres/book"
        if case=="wrong-password":
            mig["environment"]["NARRE_DB_PASSWORD"]="wrong"
        if case=="wrong-part":
            mig["environment"]["NARRE_DATABASE_URL"]="postgresql+asyncpg://runtime:hidden@postgres/book"
            mig["environment"]["NARRE_DB_USER"]="admin"
        if case in ("urls","wrong-url"):
            for svc in (app,mig):
                db_name="book" if case=="urls" else "wrong"
                svc["environment"]["NARRE_DATABASE_URL"]="postgresql+asyncpg://runtime:hidden@postgres/"+db_name
        if case=="changed-user":
            mig["environment"]["NARRE_MIGRATION_DATABASE_URL"]="postgresql+asyncpg://other:hidden@postgres/book"
        if case=="changed-port":
            app["ports"][0]["published"]="8888"
        pg = dict(
            image="pg@sha256:" + ("c" if old else "d") * 64,
            environment=dict(
                POSTGRES_USER="other" if case=="changed-user" else "admin",
                POSTGRES_DB="book", POSTGRES_PASSWORD="hidden"
            ),
            volumes=[mount(src, "/var/lib/postgresql" + ("/data" if old else ""))],
        )
        if not old: pg["user"]="0:0" if case=="root-target" else "999:999"
        if not old and case=="bad-pgdata":
            pg["environment"]["PGDATA"]="/outside"
        if case=="extra-mount":
            app["volumes"].append(mount("models","/extra"))
        out(
            dict(
                name="book",
                services=dict(postgres=pg, app=app, migrate=mig,
                              **({"alien":app} if old and case=="extra-service" else {})),
                volumes={
                    k: dict(
                        name="book_"
                        + (case[6:] if k=="backups" and str(case).startswith("alias-") else k)
                        + ("new" if k=="archives" and (case=="changed-archive" or
                               case=="different-archive" and old) else "")
                        + ("x" if (case == "mounts" and k == "models" and old) or
                              (case == "wrong-guard" and k=="pgdata" and not old) else "")
                    )
                    for k in (v, src, "pgdata", "backups", "models", "archives")
                },
            )
        )
    if "ps" in a:
        role=a[-1]
        old=arg("-f")=="old.yml"
        key="up-"+role
        image=("c" if old else "d") if role=="postgres" else ("b" if old else "a")
        c[key]=dict(Image="sha256:"+("e" if case=="wrong-up-"+role else image)*64,
                    State={"Running":role!="migrate"})
        out(key)
    if "stop" in a:
        s["stopped"] = True
        lines=Path(".narrare-pg19-upgrade.run").read_text().splitlines()
        pointer=dict(line.split("=",1) for line in lines)
        if not list(Path(pointer["EVIDENCE"]).glob("*.tar")):
            sys.exit(8)
        out()
    if "up" in a:
        if case=="abort-up":sys.exit(1)
        s["up"] = arg("-f")
        lines=Path("pg19-upgrade/state.env").read_text().splitlines()
        state=dict(line.split("=",1) for line in lines)
        s.setdefault("starts",[]).append(dict(
            stack=s["up"], marker=dbs.get("book"), parent=s.get("parent"), owner=s.get("owner"),
            legacy_read_only=s["defaults"]["17"].get("book"),
            target_read_only=s["defaults"]["19"].get("book"),
            maintenance=[name for name in c if "-legacy-" in name or "-target-" in name],
            evidence=state.get("RETURN_STEP" if s["up"]=="old.yml" else "RELEASED_UTC"),
        ))
        if s["up"]=="old.yml":s["stopped"]=False
        out()
if cmd == "volume":
    if a[1] == "ls":
        if "pgdata19" in str(a):
            out("book_pgdata19" if s.get("owner") else "")
        out({"none": "", "multiple": "book_pgdata\nother"}.get(case, "book_pgdata"))
    if a[1] == "create":
        s["owner"] = "empty"
        out("book_pgdata19")
    if a[1] == "inspect":
        if a[2]=="book_pgdata" and case=="lost-legacy":sys.exit(1)
        if "book_pgdata19" in a and not s.get("owner"):
            sys.exit(1)
        out(
            [
                dict(
                    Name=a[2],
                    Labels={
                        "com.docker.compose.project": "book",
                        "com.docker.compose.volume": a[2][5:],
                    },
                )
            ]
        )
if cmd == "ps":
    names = [k for k in c if c[k]["State"]["Running"]]
    if "label=narrare.pg19-upgrade.legacy" in str(a):
        names=[k for k in names if "-legacy-" in k]
        if case=="duplicate-label":names.append("alias")
    elif "volume=book_pgdata19" in str(a):
        names = [k for k in names if "-target-" in k]
        if case=="target-attached": names.append("alien")
    elif "volume=book_pgdata" in str(a):
        names = [k for k in names if "-legacy-" in k]
        if not s.get("stopped"):
            names += ["pg"]
        if case == "attached" or (case=="late-holder" and names and s.get("stopped")):
            names += ["intruder"]
    elif "com.docker.compose" in str(a):
        names = [] if s.get("stopped") or "service=app" in str(a) else ["pg"]
    out("\n".join(names))
if cmd == "inspect":
    n = a[1]
    if n == "pg":
        out(
            [
                dict(
                    Id=n,
                    Image="sha256:" + "c" * 64,
                    Config=dict(
                        Labels={
                            "com.docker.compose.project": "book",
                            "com.docker.compose.service": "postgres",
                        }
                    ),
                    State=dict(Running=True),
                )
            ]
        )
    if n not in c:
        sys.exit(1)
    out([c[n]])
if cmd == "stop":
    if "-legacy-" in a[-1] and "released " in dbs.get("book",""):
        state=Path("pg19-upgrade/state.env").read_text()
        s["release_evidence_before_stop"]="RELEASED_UTC=" in state
    c[a[-1]]["State"]["Running"] = False
    out()
if cmd == "rm":
    if "-legacy-" in a[-1] and case=="post-remove-change":
        s["redo"]="0/DEAD"
    c.pop(a[-1])
    out()
if cmd == "create":
    ref=next(x for x in a if "@sha256:" in x)
    migration="app.kernel.db.migrate" in a
    bad=(case=="wrong-parser" and "json.load" in str(a)) or (case=="wrong-migration" and migration)
    c["once"]=dict(Image="wrong" if bad else ref.split("@")[1],args=a,State={"Running":False})
    out("once")
if cmd == "start" and a[-1]=="once":
    a=c.pop("once")["args"]
    cmd="run"
if cmd == "start":
    c[a[-1]]["State"]["Running"] = True
    out()
if cmd == "run":
    if a[-1]=="postgres" and arg("--user")=="999:999":
        assert arg("-v")=="book_pgdata19:/var/lib/postgresql"
        sys.exit(0 if s.get("parent")=="999" and s["owner"]=="999" else 13)
    if "--name" in a:
        n = arg("--name")
        labels = dict(a[i + 1].split("=", 1) for i, t in enumerate(a) if t == "--label")
        if "-migrate-" in n and case=="replace-compose":
            Path("docker-compose.release.yml").write_text("changed")
        if case=="urls" and ("-migrate-" in n or "-verify-" in n):
            env=dict(x.split("=",1) for x in Path(arg("--env-file")).read_text().splitlines())
            db="restore_"+env["NARRE_MIGRATION_VERIFY"] if "-migrate-" in n else "book"
            assert env["NARRE_DATABASE_URL"]=="postgresql+asyncpg://runtime:hidden@127.0.0.1:5432/"+db
            if "-migrate-" in n:
                assert env["NARRE_MIGRATION_DATABASE_URL"]=="postgresql+asyncpg://admin:hidden@127.0.0.1:5432/"+db
                s["migrate_checked"]=True
            else:
                assert "NARRE_MIGRATION_DATABASE_URL" not in env
                s["verify_checked"]=True
        if "-migrate-" in n and case == "migration":
            sys.exit(1)
        if "-target-" in n and s.get("owner") == "empty":
            s["owner"] = "1999"
        if "--rm" not in a:
            c[n] = dict(
                Id=n,
                Config=dict(Labels=labels,User=arg("--user") if "--user" in a else "",
                            Env=["PGDATA=/var/lib/postgresql/"+
                                 ("data" if "-legacy-" in n else "19/docker")]),
                Image=next(t.split("@")[1] for t in a if "@sha256:" in t),
                State=dict(Running=True),
                HostConfig=dict(
                    NetworkMode=arg("--network"),
                    RestartPolicy={"Name":arg("--restart") if "--restart" in a else "no"},
                ),
                Mounts=[
                    dict(Name=a[i+1].split(":")[0], Destination=a[i+1].split(":")[1],
                         Type="volume",RW=True) for i,t in enumerate(a) if t=="-v"
                ],
            )
        out(n)
    if ".venv/bin/python" in a:
        if "Fernet" in str(a):
            if case == "key":
                sys.exit(1)
            out()
        if "urlopen" in str(a):
            if case=="abort-read":sys.exit(1)
            out()
        out(subprocess.check_output([sys.executable, *a[a.index(".venv/bin/python") + 1 :]],
            input=stdin,text=True).strip())
    if "pg_controldata" in str(a):
        if "book_pgdata19" in str(a):
            out("19\nDatabase system identifier: " + str(s.get("id", 222)))
        out(
            ("18" if case == "major" else "17")
            + "\nDatabase system identifier: "+("333" if case=="changedid" else "111")
            +"\nDatabase cluster state: shut down\n"
            "Latest checkpoint's REDO location: "
            + s.get("redo", "0/01")
            + "\nTime of latest checkpoint: today"
        )
    if "postmaster.pid" in str(a) and "chown" not in str(a):
        if case==("target-pid" if "book_pgdata19" in str(a) else "legacy-pid"):sys.exit(1)
        out()
    if "stat -c" in str(a):
        if s["owner"]=="empty":out("empty")
        parent=s.get("parent","999" if s["owner"]=="999" else "1999")
        out(parent+":700 "+s["owner"])
    if "chown" in str(a):
        if "chown 1999:1999 19" in str(a):s["parent"]="1999"
        if "chown 999:999 19" in str(a):s["parent"]="999"
        if "chown -R 999:999 19/docker" in str(a):s["owner"]="999"
        if "chown -R 1999:1999 19/docker" in str(a):s["owner"]="1999"
        out()
    if "df " in str(a):
        if case=="target-full" and "book_pgdata19" in str(a):out("1")
        out("100000000000")
    if "pg_restore" in a:
        out(s["toc"])
    if "ls " in str(a):
        out("pg_trgm\nunaccent\nvector\nplpgsql")
if cmd == "exec":
    if "pg_controldata" in str(a):
        out("17\nDatabase system identifier: 111\nLatest checkpoint\x27s REDO location: "+
            ("0/22" if case=="online-change" else s.get("redo","0/01"))+
            "\nTime of latest checkpoint: today")
    n = a[2] if a[1] == "-i" else a[1]
    if case=="archived" and "urlopen" in str(a) and "novels?include_archived=true" not in str(a):
        sys.exit(1)
    if "/proc/" in str(a):
        if case=="active-restore":sys.exit(1)
        out()
    if "cat >" in str(a):
        s["list_path"]=a[-1]
        s["list_body"]=stdin
        out()
    if "pg_isready" in a or ".venv/bin/python" in a or "cat >" in str(a) or "rm" in a:
        out()
    if "pg_dump" in a:
        out("PGDMP")
    if "pg_restore" in a:
        if "--list" in a:
            out(s["toc"])
        restored=s.setdefault("restored_dbs", [])
        if arg("-d") in restored:sys.exit(1)
        restored.append(arg("-d"))
        s["restores"] = s.get("restores", 0) + 1
        out()
    if "createdb" in a:
        dbs[a[-1]] = ""
        s["defaults"]["19"][a[-1]] = False
        out()
    if "dropdb" in a:
        s.pop("mutation",None)
        dbs.pop(a[-1])
        s["defaults"]["19"].pop(a[-1],None)
        if a[-1] in s.get("restored_dbs", []):s["restored_dbs"].remove(a[-1])
        if s.get("runtime_acl")==a[-1]:s.pop("runtime_acl")
        out()
    if "psql" in a:
        q = arg("-c")
        if "RESET " in q and "-legacy-" in n:
            if case=="reset-fails":sys.exit(1)
            if case=="replace-old":Path("old.yml").write_text("changed")
        if "pg_default_acl" in q:
            out()
        if "CREATE TABLE public.pg19_mutation" in q:
            s["mutation"]=True
            out()
        if "pg_database_size" in q:
            out("111|170012|on|" + str(s.get("size", 10000)))
        if "pg_control_system" in q:
            if "-legacy-" in n:
                out("111|180000" if case=="wrong-online-major" else "111|170012")
            out(str(999 if case=="changed-live-target" else s.get("id",222))+"|190000")
        if "pg_stat_activity" in q and "terminate" not in q:
            out("1" if case == "backend" and "-legacy-" in n else "0")
        if "queued" in q:
            out("1" if case == "jobs" or (case == "late" and "-legacy-" in n) else "0")
        if "shobj_description" in q:
            if case=="lost-decision":
                for k,v in dbs.items():
                    if "migrated " in v:dbs[k]="foreign"
            out("\n".join(f"{k}|{v}|admin|{s.get('oid', 123)}" for k, v in dbs.items()))
        if "released " in q and case=="abort-release":sys.exit(1)
        if "COMMENT ON DATABASE" in q or "default_transaction_read_only" in q:
            defaults=s["defaults"]["17" if "-legacy-" in n else "19"]
            for part in q.split(";"):
                m = re.fullmatch(
                    r'ALTER DATABASE "(\w+)" (SET default_transaction_read_only = on'
                    r'|RESET default_transaction_read_only)', part.strip()
                )
                if m:
                    defaults[m[1]] = m[2].startswith("SET")
                m = re.search(r'ALTER DATABASE "(\w+)" RENAME TO "(\w+)"', part)
                if m:
                    dbs[m[2]] = dbs.pop(m[1])
                    defaults[m[2]] = defaults.pop(m[1],False)
                m = re.search(r"""COMMENT ON DATABASE "(\w+)" IS '([^']+)' """.strip(), part)
                if m:
                    dbs[m[1]] = m[2]
            if case=="abort-return-comment" and "returned " in q:sys.exit(1)
            out()
        if case=="restore-acl":
            if q == 'CREATE ROLE "runtime" NOLOGIN':
                if s.get("runtime_role"):sys.exit(1)
                s["runtime_role"]=True
                out()
            if "FROM pg_roles WHERE rolname='runtime'" in q:
                out("1" if s.get("runtime_role") else "0")
            if 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public."novels"' in q:
                if not s.get("runtime_role"):sys.exit(1)
                s["runtime_acl"]=arg("-d")
                out()
            if "relacl" in q:
                acl="{runtime=arwd/admin}" if "-legacy-" in n or s.get("runtime_acl") else ""
                out(f"novels|r|admin|{acl}")
        if "pg_roles" in q:
            out("1" if case == "foreign" else "0")
        if "pg_namespace" in q:
            if case=="enum" and "pg_type" in q:out("1")
            if case=="operator" and "pg_depend" in q:out("1")
            out("1" if case == "tables" else "0")
        if "pg_extension" in q:
            out("pg_trgm|1.6\nunaccent|1.1\nvector|0.8.7")
        if "pg_encoding_to_char" in q:
            out("UTF8|C|C")
        if "version_num FROM" in q:
            out("abc123")
        if "attnotnull" in q:
            nullable=case=="drift-column" and "-target-" in n
            out("novels|title|"+("f" if nullable else "t")+"|text")
        if "pg_get_constraintdef" in q:
            limit="1" if case=="drift-constraint" and "-target-" in n else "0"
            out("novels|ck_title|c|t|t|CHECK ((length(title) > "+limit+"))")
        if "relkind" in q and "relname" in q and "relacl" not in q:
            out("r|novels\nS|seq")
        if "COPY (" in q:
            out("changed" if s.get("mutation") and "-target-" in n else "row")
        if "is_called" in q:
            out("1|t")
        if "count(*)" in q:
            out("0")
        if (
            "pg_terminate_backend" in q
            or "ALTER DATABASE" in q
            or "api_key" in q
            or "chapter_id" in q
            or "pg_constraint" in q
            or "relacl" in q
            or "attnotnull" in q
            or "indexdef" in q
            or "GRANT " in q
        ):
            out()
        if "pg_sleep" in q:
            out()
raise SystemExit(91)
'''


CRASH_WRITES = """
import os
import re
import subprocess
import sys
from pathlib import Path

replace = os.replace
unlink = os.unlink
invoke = subprocess.run
counts = {}

def around(site, operation, *args, **kwargs):
    counts[site] = counts.get(site, 0) + 1
    address = f"{site}#{counts[site]}"
    for edge in ("before", "after"):
        with Path("writes").open("a") as log:
            print(f"{address}:{edge}", file=log)
        if os.environ.get("PG19_TEST_CUT") == f"{address}:{edge}":
            os._exit(73)
        if edge == "before":
            result = operation(*args, **kwargs)
    return result

def phase():
    frame = sys._getframe(1)
    while frame:
        name = frame.f_code.co_name
        if name in {"identify", "load", "probe", "fresh", "quiesce", "switch",
                    "restore", "migrate", "promote", "verify", "release", "rollback",
                    "execute"}:
            return name
        frame = frame.f_back
    raise AssertionError("write outside a transition")

def replace_file(src, dst, *args, **kwargs):
    name = Path(dst).name
    archive = re.fullmatch(r"narrare-pg19-.+-[0-9a-f]{32}\\.(pending|tar)", name)
    if archive:
        name = "pending-package" if archive[1] == "pending" else "package"
    return around(f"{phase()}/{name}", replace, src, dst, *args, **kwargs)

def unlink_file(path, *args, **kwargs):
    if str(path).endswith(".narrare-pg19-upgrade.pending"):
        return around(f"{phase()}/retire-journal", unlink, path, *args, **kwargs)
    if str(path).endswith("/narrare.dump") and Path(path).exists():
        return around(f"{phase()}/retire-dump", unlink, path, *args, **kwargs)
    if Path(path).parent.name == "pg19-upgrade" and Path(path).exists():
        name = Path(path).name
        if name in {"previous.yml", "source.txt", "target.txt", "target-migrated.txt",
                    "report", "reference.list"}:
            return around(f"{phase()}/retire-{name}", unlink, path, *args, **kwargs)
    return unlink(path, *args, **kwargs)

def docker(args, *rest, **kwargs):
    if args[0] != "docker":
        return invoke(args, *rest, **kwargs)
    command = args[1]
    operation = None
    if command in {"run", "start", "stop", "rm", "create"}:
        name = args[args.index("--name") + 1] if "--name" in args else args[-1]
        role = re.fullmatch(r"narrare-pg19-(legacy|target|verify|migrate)-book", name)
        if role:
            operation = command + "-" + role[1]
        elif command == "start" and name == "once":
            # The fake stores the arguments to `docker create` until start.
            import json
            created = json.loads(Path("docker.json").read_text())["containers"]["once"]["args"]
            if "app.kernel.db.migrate" in created:
                operation = "start-migrate"
            elif any("chown " in item for item in created):
                operation = "ownership"
    elif command == "volume" and args[2] == "create":
        operation = "create-volume"
    elif command == "compose" and len(args) > 4 and args[4] in {"stop", "up"}:
        operation = args[4] + "-" + args[3]
    elif command == "exec":
        if "createdb" in args or "dropdb" in args:
            operation = "createdb" if "createdb" in args else "dropdb"
        elif "pg_dump" in args:
            operation = "dump-partial"
        elif args[-1].endswith(".list") and "sh" in args:
            operation = "restore-list"
        elif args[-1].endswith(".list") and "rm" in args:
            operation = "remove-restore-list"
        elif "pg_restore" in args and "--single-transaction" in args:
            operation = "restore-transaction"
        elif "psql" in args:
            sql = args[-1]
            marker = re.findall(r"narrare-pg19-upgrade (\\w+) ", sql)
            if "COMMENT ON DATABASE" in sql and marker:
                operation = marker[-1]
            elif "default_transaction_read_only" in sql:
                operation = "read-only-default"
            elif "GRANT " in sql:
                operation = "restore-grants"
            elif "CREATE ROLE " in sql:
                operation = "restore-role"
    if operation:
        return around(f"{phase()}/{operation}", invoke, args, *rest, **kwargs)
    return invoke(args, *rest, **kwargs)

os.replace = replace_file
os.unlink = unlink_file
subprocess.run = docker
"""


class Run:
    def __init__(self, root: Path) -> None:
        self.home = root / "install"
        self.home.mkdir()
        self.proof = root / "proof"
        self.proof.mkdir()
        self.work = self.home / "pg19-upgrade"
        self.state = self.work / "state.env"
        self.data = self.home / "docker.json"
        self.bin = root / "bin"
        self.bin.mkdir()
        fake = self.bin / "docker"
        fake.write_text(CLIENT)
        (self.bin / "reply.py").write_text(FAKE)
        for name in ("request", "response"):
            os.mkfifo(self.home / name)
        fake.chmod(0o700)
        (self.home / ".env").write_text(f"NARRE_IMAGE={APP}\nNARRE_SECRET_KEY=secret\n")
        for file in ("old.yml", "docker-compose.release.yml"):
            (self.home / file).write_text(file)
        self.data.write_text(
            json.dumps(
                {
                    "containers": {},
                    "dbs": {"book": ""},
                    "defaults": {"17": {"book": False}, "19": {"book": False}},
                    "toc": "".join(COMMENTS) + "4; 1259 42 TABLE public novels admin\n"
                    "5; 0 42 TABLE DATA public novels admin\n"
                    "6; 3079 1 EXTENSION - pg_trgm\n7; 3079 2 EXTENSION - unaccent\n"
                    "8; 3079 3 EXTENSION - vector\n9; 1259 44 SEQUENCE public seq admin\n"
                    "10; 0 44 SEQUENCE SET public seq admin\n",
                }
            )
        )

    @property
    def log(self) -> str:
        return (self.home / "log").read_text() if (self.home / "log").exists() else ""

    @property
    def data_now(self) -> dict[str, Any]:
        return json.loads(self.data.read_text())

    def change(self, **kw: object) -> None:
        self.data.write_text(json.dumps(self.data_now | kw))

    def __call__(
        self,
        mode: str = "upgrade",
        *,
        fail: str = "",
        case: str = "",
        error: str = "",
        extra: Sequence[str] = (),
        env: dict[str, str] | None = None,
        cut: str = "",
        trace: bool = False,
        use_pointer: bool = False,
    ) -> str:
        assert TOOL.exists()
        if case:
            self.change(case=case)
        args = [mode] if use_pointer else [mode, "--evidence-dir", str(self.proof)]
        if mode == "upgrade":
            args += ["--previous-compose", "old.yml", "--previous-image", OLD, "--app-image", APP]
        offset = len(self.log)
        if cut or trace:
            (self.bin / "sitecustomize.py").write_text(CRASH_WRITES)
            (self.home / "writes").unlink(missing_ok=True)
        p = subprocess.run(  # noqa: S603
            ["bash", str(TOOL), *args, *extra],  # noqa: S607
            cwd=self.home,
            env={
                "PATH": f"{self.bin}:{os.environ['PATH']}",
                "PROMOTE": "promote",
                "PG19_FAIL_AFTER": fail,
                **({"PYTHONPATH": str(self.bin), "PG19_TEST_CUT": cut} if cut or trace else {}),
                **(env or {}),
            },
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.last = self.log[offset:]
        if cut:
            assert p.returncode == 73, (cut, p.returncode, p.stderr, self.last[-1200:])
            assert (self.home / "writes").read_text().splitlines()[-1] == cut
            return p.stdout
        assert p.returncode == int(bool(error or fail)), (p.stderr, self.last[-1200:])
        if fail or error:
            assert len(p.stderr.splitlines()) == 1 and "Traceback" not in p.stderr
            prefix = "unclear:" if mode == "status" else "refused:"
            assert p.stderr.startswith(prefix) and (error or fail) in p.stderr, (
                p.stderr,
                self.last[-1200:],
            )
        return p.stdout


@pytest.fixture(autouse=True)
def require_fake_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject an unisolated tool invocation before starting Bash."""
    invoke: Callable[..., subprocess.CompletedProcess[Any]] = subprocess.run

    def guarded(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
        if str(TOOL) in args:
            path = kwargs.get("env", {}).get("PATH", "")
            expected = Path(kwargs["cwd"]).parent / "bin" / "docker"
            assert path and shutil.which("docker", path=path) == str(expected), (
                "missing fake Docker PATH"
            )
            assert expected.read_text() == CLIENT
        return invoke(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", guarded)


@pytest.fixture
def run(tmp_path: Path) -> Iterator[Run]:
    session = Run(tmp_path)
    with (
        (tmp_path / "fake-docker.log").open("w") as log,
        subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", SERVER, str(os.getpid())],
            cwd=session.home,
            stdout=log,
            stderr=log,
        ) as proc,
    ):
        try:
            yield session
        finally:
            proc.terminate()


def order(text: str, *parts: str) -> None:
    pos = 0
    for part in parts:
        pos = text.index(part, pos) + len(part)


def leftover(run: Run, name: str) -> None:
    run.change(
        containers={
            name: {
                "Id": name,
                "Config": {
                    "Labels": {"narrare.pg19-upgrade.legacy": "book_pgdata"},
                    "User": "999:999",
                    "Env": ["PGDATA=/var/lib/postgresql/data"],
                },
                "Image": "sha256:" + "c" * 64,
                "State": {"Running": True},
                "HostConfig": {"NetworkMode": "none"},
                "Mounts": [
                    {
                        "Name": "book_pgdata",
                        "Destination": "/var/lib/postgresql/data",
                        "RW": True,
                        "Type": "volume",
                    }
                ],
            }
        }
    )


def scratch(run: Run) -> str:
    return next(k for k in run.data_now["dbs"] if k.startswith("restore_"))


def stale(run: Run) -> None:
    run()
    run.change(redo="0/02")
    run("release", error="control record changed")


def lose(run: Run) -> None:
    shutil.rmtree(run.work)
    next(run.proof.glob("*.tar")).unlink()


def check_package(run: Run) -> None:
    path = next(run.proof.glob("*.tar"))
    with tarfile.open(path) as archive:
        assert {"source.txt", "target.txt", "target-migrated.txt", "SHA256SUMS", "report"} <= set(
            archive.getnames()
        )
        assert not any(
            n.endswith((".dump", "recovery.env", "migration.env")) for n in archive.getnames()
        )
    assert b"hidden" not in path.read_bytes()


def tamper_package(run: Run) -> None:
    path = next(run.proof.glob("*.tar"))
    path.write_bytes(path.read_bytes().replace(b"abc123", b"abcdef"))
    shutil.rmtree(run.work)


def pair(
    table: str = "notes",
    name: str = "ck_notes_ck_notes_note_type",
    col: str = "note_type",
    values: tuple[str, ...] = ("a", "it''s"),
) -> tuple[str, str]:
    left = ", ".join(f"'{v}'::character varying" for v in values)
    right = ", ".join(f"('{v}'::character varying)::text" for v in reversed(values))
    prefix = f"constraint|{table}|{name}|c|t|t|CHECK ((({col})::text = ANY ("
    return prefix + f"(ARRAY[{left}])::text[])))", prefix + f"ARRAY[{right}])))"


def test_measured_deparse_pairs_are_equal() -> None:
    for a, b in (pair(), pair("voice_profiles", "ck_voice_profiles_subject_kind", "subject_kind")):
        assert module().equivalent([a], [b])


def test_a_changed_not_null_turns_red() -> None:
    assert not module().equivalent(["column|notes|note_type|t"], ["column|notes|note_type|f"])


@pytest.mark.parametrize("expr", ["::text::text", "::text || 'x'", "::text || lower('x')"])
def test_a_changed_check_predicate_under_the_same_name_turns_red(expr: str) -> None:
    a, b = pair()
    assert not module().equivalent([a], [b.replace("::text", expr, 1)])


@pytest.mark.parametrize("values", [("a",), ("a", "b"), ("a", "it''s", "b")])
def test_changed_allowed_values_under_the_same_check_name_turn_red(values: tuple[str, ...]) -> None:
    assert not module().equivalent([pair()[0]], [pair(values=values)[1]])


def test_an_unexpected_catalog_object_turns_red() -> None:
    assert not module().equivalent(["index|x"], [])
    assert not module().equivalent([], ["index|x"])


def test_a_name_only_check_comparison_is_not_accepted() -> None:
    a, b = pair()
    for before, after in [
        ("'a'", "E'a'"),
        ("'a'", "$$a$$"),
        ("::text,", "::text::text,"),
        ("note_type", "other"),
        (")))", "))) OR true"),
    ]:
        assert not module().equivalent([a], [b.replace(before, after)])
    for x, y in (
        pair("other"),
        pair("notes", "other"),
        pair("notes", "ck_notes_ck_notes_note_type", "other"),
    ):
        assert not module().equivalent([x], [y])


def test_a_prepared_restore_requires_exactly_the_three_extension_comments() -> None:
    toc = "".join(COMMENTS) + "4; 1259 42 TABLE public novels admin\n"
    for bad in (
        toc + COMMENTS[0],
        toc + "5; 0 0 COMMENT - TABLE novels\n",
        toc.replace(COMMENTS[0], ""),
        toc + "5; 1259 43 TABLE public alien admin\n",
    ):
        with pytest.raises(ValueError):
            module().filter_toc(bad, toc)


def test_prepared_restore_with_filtered_toc_or_no_comments_is_equal() -> None:
    tables = "".join(f"{i}; 1259 {i} TABLE public t{i} admin\n" for i in range(4, 292))
    toc = "".join(COMMENTS) + tables
    assert module().filter_toc(toc, toc) == tables


def test_refuses_when_no_legacy_volume_belongs_to_the_project(run: Run) -> None:
    run(case="none", error="legacy")
    assert " stop" not in run.log and "pg_controldata" not in run.log


def test_refuses_an_ambiguous_legacy_volume_without_a_name(run: Run) -> None:
    run(case="multiple", error="ambiguous")


def test_refuses_a_legacy_volume_the_previous_file_does_not_mount(run: Run) -> None:
    run(case="wrongmount", error="mount")


def test_refuses_a_legacy_volume_that_is_not_postgresql_17(run: Run) -> None:
    run(case="major", error="17")


def test_refuses_a_second_container_attached_to_the_source(run: Run) -> None:
    run(case="attached", error="attached")


def test_refuses_when_backups_or_models_change_between_the_files(run: Run) -> None:
    run(case="mounts", error="models")


def test_refuses_when_env_names_another_database_or_user(run: Run) -> None:
    run(case="db", error="database")


def test_refuses_images_given_by_tag(run: Run) -> None:
    run(extra=["--app-image", "app:latest"], error="digest")


def test_refuses_an_app_image_that_env_does_not_bind(run: Run) -> None:
    run(extra=["--app-image", OLD], error="NARRE_IMAGE")


def test_every_run_dumps_after_the_effective_stop(run: Run) -> None:
    run()
    order(
        run.log,
        "old.yml stop",
        "--name " + LEG,
        "SET default_transaction_read_only = on",
        "pg_dump --format=custom --no-owner",
        "stop " + LEG,
        "--name " + TGT,
    )
    assert " up " not in run.log


def test_refuses_active_jobs_while_the_app_is_still_running(run: Run) -> None:
    run(case="jobs", error="jobs")
    assert " stop" not in run.log


def test_rechecks_jobs_after_the_effective_stop(run: Run) -> None:
    run(case="late", error="jobs")
    assert "old.yml stop" in run.log and "pg_dump" not in run.log


def test_refuses_a_foreign_backend_in_the_maintenance_container(run: Run) -> None:
    run(case="backend", error="backend")
    assert "pg_dump" not in run.log


def test_discards_the_dump_when_the_legacy_cluster_ran_in_between(run: Run) -> None:
    run(fail="dump")
    run.change(redo="0/02")
    assert "03-dump: discarded" in run()
    assert run.log.count("pg_dump --format") == 2


def test_the_maintenance_container_has_no_network(run: Run) -> None:
    run(fail="dump")
    assert any(
        "--network none" in item and "--name " + LEG in item for item in run.log.splitlines()
    )


def test_a_leftover_maintenance_container_is_stopped_and_the_record_read_anew(run: Run) -> None:
    run(fail="dump")
    leftover(run, LEG)
    run()
    order(run.last, "stop " + LEG, "pg_controldata")


def test_the_promotion_sets_the_read_only_default_in_the_same_transaction(run: Run) -> None:
    run()
    line = next(item for item in run.log.splitlines() if "RENAME TO" in item)
    order(
        line,
        "-c ALTER DATABASE",
        "SET default_transaction_read_only = on",
        "RENAME TO",
        "previous ",
        "RENAME TO",
        "promoted ",
    )


def test_promotion_without_a_previous_target_omits_rename_and_comment(run: Run) -> None:
    run.change(dbs={})
    run()
    line = next(item for item in run.log.splitlines() if "RENAME TO" in item)
    assert line.count("RENAME TO") == 1 and "previous" not in line


def test_release_holds_the_source_while_releasing(run: Run) -> None:
    run()
    run("release")
    order(
        run.last, "--name " + LEG, "RESET default_transaction_read_only", "released ", "stop " + LEG
    )


def test_release_refuses_and_invalidates_when_the_source_changed(run: Run) -> None:
    run()
    run.change(redo="0/02")
    run("release", error="control record changed")
    assert "stale " in run.data_now["dbs"]["book"] and "released " not in run.last


def test_release_repeated_after_the_transaction_only_starts_the_app(run: Run) -> None:
    run()
    run("release")
    run("release")
    assert "RESET " not in run.last and " up " in run.last


def test_upgrade_in_app_verified_rejects_a_changed_source(run: Run) -> None:
    run()
    run.change(redo="0/02")
    run(error="control record changed")
    assert "stale " in run.data_now["dbs"]["book"]


def test_scratch_recorded_but_unmarked_passes_phase_c(run: Run) -> None:
    run(fail="createdb")
    run()
    assert "createdb" not in run.last and "scratch " in run.last


def test_resume_reuses_our_marked_scratch_database(run: Run) -> None:
    run(env={"PROMOTE": ""}, error="word")
    run()
    assert "createdb" not in run.last and "dropdb" not in run.last


def test_resume_refuses_a_foreign_database_under_the_scratch_name(run: Run) -> None:
    run(fail="createdb")
    run.change(dbs={**run.data_now["dbs"], scratch(run): "foreign"})
    run(error="foreign")
    assert "dropdb" not in run.last


def test_resume_after_the_rename_never_renames_again(run: Run) -> None:
    run(fail="renamed")
    run()
    assert "RENAME" not in run.last


def test_resume_ends_a_leftover_restore_before_restoring(run: Run) -> None:
    run(fail="createdb")
    run()
    order(run.last, "pg_terminate_backend", "pg_restore --exit-on-error")


def test_interrupted_migration_restores_the_scratch_anew(run: Run) -> None:
    run(case="migration", error="migration")
    run(case="ok")
    order(run.last, "dropdb", "createdb", "pg_restore --exit-on-error")


def test_migration_marker_is_set_last_and_decides(run: Run) -> None:
    run(env={"PROMOTE": ""}, error="word")
    assert "REVISION_MIGRATED=abc123" in run.state.read_text()
    run.change(
        dbs={
            **run.data_now["dbs"],
            scratch(run): run.data_now["dbs"][scratch(run)]
            .replace("migrated", "migrating")
            .replace("abc123→abc123", "20260101T000000000000Z"),
        }
    )
    run()
    assert "dropdb" in run.last


def test_a_scratch_changed_after_migration_is_not_promoted(run: Run) -> None:
    run(env={"PG19_MUTATE_AFTER_MIGRATE": "1"}, error="changed")
    assert "discarded " in run.log and "RENAME" not in run.log


def test_return_from_stale_starts_with_returned(run: Run) -> None:
    stale(run)
    run("return-to-17")
    order(run.last, "returned ", "old.yml up")


def test_the_target_container_is_isolated_and_survives_an_abort(run: Run) -> None:
    run(fail="renamed")
    assert (
        run.data_now["containers"][TGT]["HostConfig"]["NetworkMode"] == "none"
        and "--restart unless-stopped" in run.log
    )


def test_the_regular_server_cannot_open_the_migration_volume(run: Run) -> None:
    run.change(owner="999")
    run()

    def regular_start() -> int:
        return subprocess.run(  # noqa: S603
            [
                str(run.bin / "docker"),
                "run",
                "--rm",
                "--network",
                "none",
                "--user",
                "999:999",
                "-v",
                "book_pgdata19:/var/lib/postgresql",
                "pg@sha256:" + "d" * 64,
                "postgres",
            ],
            cwd=run.home,
            env={"PATH": f"{run.bin}:{os.environ['PATH']}"},
            capture_output=True,
            timeout=5,
        ).returncode

    assert regular_start() == 13
    run("release")
    assert regular_start() == 0


def test_the_ownership_handover_follows_the_released_marker(run: Run) -> None:
    run()
    run("release")
    order(run.last, "released ", "stop " + TGT, "chown -R 999")


def test_the_target_container_is_reused_after_a_stale_marking(run: Run) -> None:
    stale(run)
    run()
    assert "--name " + TGT not in run.last and "abandoned_" in run.last


def test_an_untrusted_or_foreign_package_is_refused(run: Run) -> None:
    run()
    shutil.rmtree(run.work)
    next(run.proof.glob("*.tar")).write_bytes(b"bad")
    run("release", error="package")


def test_the_recovery_package_is_written_before_phase_b(run: Run) -> None:
    run(fail="dump")
    assert next(run.proof.glob("*.tar")).stat().st_mode & 0o777 == 0o600


def test_the_admission_transfers_an_empty_owned_target(run: Run) -> None:
    run.change(owner="999")
    run()
    order(run.log, "--user 999:999", "chown 1999", "chown -R 1999")


def test_the_admission_refuses_foreign_or_released_targets(run: Run) -> None:
    run.change(owner="999")
    run(case="foreign", error="empty")
    assert "chown -R" not in run.log


def test_the_handover_gives_the_parent_directory_last(run: Run) -> None:
    run()
    run("release")
    order(run.last, "chown -R 999", "chown 999:999", " up ")


def test_the_handover_is_repeatable_after_an_abort(run: Run) -> None:
    run()
    run("release", fail="handover-cluster")
    run("release")
    assert run.data_now["owner"] == "999"


def test_the_recovery_package_holds_the_comparison_data_and_no_secret(run: Run) -> None:
    run()
    check_package(run)


def test_restore_state_verifies_the_package_before_use(run: Run) -> None:
    run()
    tamper_package(run)
    run("release", error="manifest")


def test_container_names_derive_from_the_project(run: Run) -> None:
    run()
    assert all(
        "narrare-pg19-" + r + "-book" in run.log for r in ("legacy", "target", "verify", "migrate")
    )


def test_the_parent_directory_is_0700_and_verified_before_any_access(run: Run) -> None:
    run.change(owner="999")
    run()
    order(run.log, "chmod 0700", "chown 1999", "stat -c", "--name " + TGT)


def test_an_interrupted_takeover_completes_offline_with_the_admission_record(run: Run) -> None:
    run.change(owner="999")
    run(fail="admission-parent")
    run()
    order(run.last, "chown -R 1999", "--user 1999:1999")


def test_a_mixed_target_without_admission_record_is_refused(run: Run) -> None:
    run.change(owner="mixed")
    run(error="admission")
    assert "chown -R" not in run.log


def test_release_makes_up_its_offline_evidence_before_the_target_server_is_removed(
    run: Run,
) -> None:
    run()
    run("release", fail="release-commit")
    assert TGT in run.data_now["containers"]
    run("release")
    assert "RELEASED_UTC=" in run.state.read_text() and "RESET " not in run.last


def test_the_handover_resumes_from_verified_offline_evidence_without_catalog_access(
    run: Run,
) -> None:
    run()
    run("release", fail="handover-cluster")
    shutil.rmtree(run.work)
    run("release")
    assert "psql" not in run.last and run.data_now["owner"] == "999"


def test_no_return_and_no_takeover_with_unclear_identity(run: Run) -> None:
    run.change(owner="mixed")
    run(error="admission")
    run("return-to-17", error="identity")
    assert "RESET" not in run.log


def test_the_admission_rule_requires_a_current_verified_record(run: Run) -> None:
    run.change(owner="999")
    run(fail="admission-parent")
    run.change(id=333)
    run(error="identifier")
    assert "chown -R" not in run.last


def test_an_admission_record_never_undoes_a_release(run: Run) -> None:
    run.change(owner="999")
    run(fail="admission-record")
    run.change(dbs={"book": PREFIX + "released " + "a" * 32 + " 20260201T000000000000Z"})
    run(error="released")
    assert "chown -R" not in run.last


def test_package_selection_without_catalog_uses_the_pointer_run_and_offline_bindings(
    run: Run,
) -> None:
    run()
    run("release", fail="handover-cluster")
    shutil.rmtree(run.work)
    run.change(id=444)
    run("release", error="identifier")
    assert "chown" not in run.last


def test_the_released_marker_is_reconstructed_losslessly(run: Run) -> None:
    run()
    run("release")
    state = dict(item.split("=", 1) for item in run.state.read_text().splitlines())
    assert (
        run.data_now["dbs"]["book"]
        == PREFIX + "released " + state["RUN_ID"] + " " + state["RELEASED_UTC"]
    )


def test_return_needs_a_marker_that_proves_no_release(run: Run) -> None:
    run()
    run.change(dbs={"book": ""})
    run("return-to-17", error="marker")
    assert "RESET " not in run.last


def test_return_sets_returned_before_the_old_app_starts(run: Run) -> None:
    run()
    run("return-to-17")
    order(run.last, "returned ", "RESET default_transaction_read_only", "old.yml up")


def test_return_resumes_after_an_abort_right_after_returned(run: Run) -> None:
    run()
    run("return-to-17", fail="returned")
    run("return-to-17")
    order(run.last, "RESET default_transaction_read_only", "old.yml up")


def test_return_after_release_is_refused(run: Run) -> None:
    run()
    run("release")
    run("return-to-17", error="released")


def test_release_is_refused_for_a_returned_or_stale_run(run: Run) -> None:
    stale(run)
    run("release", error="stale")
    run("return-to-17")
    run("release", error="returned")


def test_return_without_state_is_refused_whatever_arguments_are_passed(run: Run) -> None:
    run()
    lose(run)
    run("return-to-17", error="package")


def test_a_returned_promotion_is_set_aside_by_the_next_run(run: Run) -> None:
    run()
    run("return-to-17")
    run()
    assert "abandoned_" in run.last


def test_lost_state_refuses_adoption_release_and_return_even_with_a_matching_other_volume(
    run: Run,
) -> None:
    run()
    lose(run)
    run(error="package")
    run("release", error="package")
    run("return-to-17", error="package")


def test_release_refuses_a_report_of_another_run(run: Run) -> None:
    run()
    (run.work / "report").write_text("another")
    run("release", error="report")


def test_a_mutated_restore_is_refused_before_promotion(run: Run) -> None:
    run(env={"PG19_MUTATE_AFTER_RESTORE": "1"}, error="fingerprint")
    assert run.data_now["restores"] == 2 and "RENAME" not in run.log


def test_promotion_needs_the_word(run: Run) -> None:
    run(env={"PROMOTE": "wrong"}, error="word")
    assert "RENAME" not in run.log


def test_wrong_key_refuses_promotion(run: Run) -> None:
    run(case="key", error="decrypt")
    assert "RENAME" not in run.log


def test_fingerprint_reads_is_called_and_streams_the_digest(run: Run) -> None:
    run()
    assert (
        "is_called" in run.log
        and "migration_row::text" in run.log
        and "ORDER BY migration_row::text" in run.log
    )


def test_two_work_dirs_yield_one_run(run: Run) -> None:
    run(fail="dump")
    run(extra=["--work-dir", "elsewhere"], error="work dir")


def test_a_second_run_is_refused_by_the_lock(run: Run) -> None:
    with (run.home / ".narrare-pg19-upgrade.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run(error="lock")


def test_refuses_a_work_dir_below_a_build_context(run: Run) -> None:
    (run.home / "Dockerfile").touch()
    run(error="build context")


def test_refuses_a_tampered_state_file(run: Run) -> None:
    run(fail="dump")
    run.state.write_text("RUN_ID=$(touch bad)\n")
    run(error="state")
    assert not (run.home / "bad").exists()


def test_refuses_a_changed_dump(run: Run) -> None:
    run(fail="dump")
    (run.work / "narrare.dump").write_bytes(b"changed")
    run(error="dump")


def test_refuses_another_target_cluster(run: Run) -> None:
    run(fail="renamed")
    run.change(id=444)
    run(error="identifier")


def test_refuses_a_database_above_the_supported_size(run: Run) -> None:
    run.change(size=5368709121)
    run(error="5 GiB")
    assert " stop" not in run.log


def test_refuses_below_either_free_space_floor(run: Run) -> None:
    run(extra=["--min-free-bytes", str(2**62)], error="space")
    run(extra=["--min-dump-free-bytes", str(2**62)], error="space")
    assert " stop" not in run.log


def test_removes_a_stale_recovery_env_at_start(run: Run) -> None:
    run(fail="dump")
    (run.work / "recovery.env").write_text("secret")
    run()
    assert not (run.work / "recovery.env").exists()


def test_removes_its_leftover_containers_at_start(run: Run) -> None:
    run(fail="verify-started")
    run()
    order(run.last, "stop narrare-pg19-verify-book", "--name narrare-pg19-verify-book")


def test_no_secret_reaches_log_or_state(run: Run) -> None:
    run()
    assert all(word not in run.log + run.state.read_text() for word in ("hidden", "=secret"))


def test_a_wrong_legacy_volume_is_never_unlocked(run: Run) -> None:
    run()
    run(extra=["--legacy-volume", "wrong"], error="legacy")
    assert "RESET " not in run.last


def test_the_tool_and_the_guard_share_the_marker_prefix() -> None:
    assert (
        PREFIX in TOOL.read_text()
        and PREFIX in (TOOL.parents[1] / "app/kernel/db/revisions.py").read_text()
    )


def test_split_role_inventory_binds_acl_to_catalog() -> None:
    mod = module()
    job = mod.Upgrade(types.SimpleNamespace(mode="upgrade", work_dir="work"))
    job.user = "postgres"
    source = "table|novels|1|hash\n"
    reference = [
        "ACL - SCHEMA public pg_database_owner",
        "ACL public FUNCTION gtrgm_in(cstring) postgres",
        "TABLE public novels postgres",
        "TABLE DATA public novels postgres",
        "ACL public TABLE novels postgres",
        "DEFAULT ACL public DEFAULT PRIVILEGES FOR TABLES postgres",
    ]
    toc = "".join(COMMENTS) + "".join(f"{i}; 0 0 {line}\n" for i, line in enumerate(reference, 4))
    reference.extend(line.split(" ", 3)[3].strip() for line in COMMENTS)
    job.inventory(toc, source, set(reference))
    for other in ("other", "lower", "new_extension"):
        with pytest.raises(ValueError):
            job.inventory(toc.replace("gtrgm_in", other), source, set(reference))


def test_status_reads_catalog_after_work_loss_without_evidence(run: Run) -> None:
    run()
    lose(run)
    assert "promoted " in run("status")
    assert not run.work.exists()
    assert " stop " not in run.last and "chown" not in run.last


def test_admission_record_requires_package_commit(run: Run) -> None:
    run.change(owner="999")
    run(fail="admission-parent")
    tamper_package(run)
    run(error="manifest")
    assert "chown" not in run.last


def test_return_rejects_another_target(run: Run) -> None:
    run()
    run.change(id=444)
    run("return-to-17", error="identifier")
    assert "RESET " not in run.last


def test_promoted_lost_work_recovers_without_repeating_rename(run: Run) -> None:
    run(fail="renamed")
    shutil.rmtree(run.work)
    run()
    assert "RENAME" not in run.last and "pg_dump" not in run.last
    assert (run.work / "report").exists()


def test_previously_released_volume_cannot_be_readmitted(run: Run) -> None:
    run()
    run("release")
    run(error="released")
    assert "chown" not in run.last and "pg_dump" not in run.last


def test_foreign_catalog_without_binding_cannot_be_adopted(run: Run) -> None:
    run.change(
        owner="1999", dbs={"book": PREFIX + "promoted " + "c" * 32 + " 20260201T000000000000Z"}
    )
    run(error="empty")
    assert "RENAME" not in run.last and "RESET " not in run.last


def test_raw_constraint_difference_with_no_matching_grammar() -> None:
    a, b = pair()
    for bad in (
        b.replace("ARRAY[", "ARRAY[upper("),
        b.replace("::text,", "::text::text,"),
        b + " trailing",
        b.replace("'a'", "'a' || 'z'"),
        b.replace("note_type)", "other)"),
        b.replace("|t|t|", "|f|t|"),
    ):
        assert not module().equivalent([a], [bad])
        assert module().equivalent([bad], [bad])


def test_rejects_a_modified_state_even_with_rewritten_manifest(run: Run) -> None:
    import hashlib

    run(fail="renamed")
    data = run.state.read_text()
    run.state.write_text(data + "RELEASED_UTC=20260201T000000000000Z\n")
    manifest = run.work / "SHA256SUMS"
    manifest.write_text(
        manifest.read_text().replace(
            hashlib.sha256(data.encode()).hexdigest(),
            hashlib.sha256(run.state.read_bytes()).hexdigest(),
        )
    )
    run("release", error="state")
    assert "chown" not in run.last


def test_missing_work_dir_and_missing_pointer_refuse_existing_target(run: Run) -> None:
    run()
    lose(run)
    (run.home / ".narrare-pg19-upgrade.run").unlink()
    run(error="empty")
    assert "dropdb" not in run.last and "RESET" not in run.last


def test_unrelated_directory_is_not_cleaned(run: Run) -> None:
    other = run.home / "elsewhere"
    other.mkdir()
    key = other / "recovery.env"
    key.write_text("unrelated")
    run(extra=["--work-dir", str(other)], error="unbound")
    assert key.read_text() == "unrelated"


def test_unfinished_release_never_goes_back_to_17(run: Run) -> None:
    run()
    run("release", fail="release-commit")
    run("return-to-17", error="released")
    assert "RESET " not in run.last


def test_run_rejects_same_major_record_under_another_marker(run: Run) -> None:
    run()
    run.change(dbs={"book": PREFIX + "promoted " + "f" * 32 + " 20260201T000000000000Z"})
    run("release", error="run mismatch")
    assert "RESET " not in run.last


def test_status_read_only_keeps_secret_and_catalog(run: Run) -> None:
    run()
    secret = run.work / "recovery.env"
    secret.write_text("private")
    assert "promoted " in run("status")
    assert secret.read_text() == "private"
    assert "ALTER DATABASE" not in run.last


def test_interrupt_after_admission_record_reinspects_before_chown(run: Run) -> None:
    run.change(owner="999")
    run(fail="admission-record")
    run(case="foreign", error="empty")
    assert "chown" not in run.last


def test_mixed_owner_with_no_readable_catalog_cannot_return(run: Run) -> None:
    run.change(owner="999")
    run(fail="admission-parent")
    run("return-to-17", error="identity")
    assert "RESET" not in run.last and "chown" not in run.last


def test_mutation_hooks_change_the_scratch_database_not_comparison_files(run: Run) -> None:
    run(env={"PG19_MUTATE_AFTER_RESTORE": "1"}, error="fingerprint")
    assert "CREATE TABLE public.pg19_mutation" in run.last
    assert "mutation|restore" not in (run.work / "target.txt").read_text()


@pytest.mark.parametrize(
    "line", ["NARRE_DB_NAME=wrong", "NARRE_DB_USER=wrong", "POSTGRES_USER=wrong"]
)
def test_env_role_and_database_bindings_precede_stop(run: Run, line: str) -> None:
    with (run.home / ".env").open("a") as f:
        print(line, file=f)
    run(error="binding")
    assert " stop" not in run.log


def test_missing_marker_after_promotion_cannot_start_another_dump(run: Run) -> None:
    run()
    run.change(dbs={"book": ""})
    run(error="marker")
    assert "RENAME" not in run.last and "pg_dump" not in run.last


def test_legacy_volume_rejects_a_foreign_mount_with_the_same_label(run: Run) -> None:
    run(fail="dump")
    leftover(run, LEG)
    current = run.data_now["containers"]
    current[LEG]["Mounts"][0]["Name"] = "unrelated"
    run.change(containers=current)
    run(error="mount")
    assert "stop " + LEG not in run.last


def test_release_requires_the_promoted_database_oid(run: Run) -> None:
    run()
    run.change(oid=2222)
    run("release", error="OID")
    assert "RESET " not in run.last


def test_no_takeover_on_ambiguous_inspection_before_dump(run: Run) -> None:
    run.change(owner="mixed")
    run(error="admission")
    assert " stop" not in run.last and "pg_dump" not in run.last


def test_release_repairs_offline_record_after_work_loss(run: Run) -> None:
    run()
    run("release", fail="release-commit")
    shutil.rmtree(run.work)
    run("release")
    assert "RELEASED_UTC=" in run.state.read_text()
    assert "RESET " not in run.last


def test_work_loss_with_returned_marker_resumes_before_old_start(run: Run) -> None:
    run()
    run("return-to-17", fail="returned")
    shutil.rmtree(run.work)
    run("return-to-17")
    order(run.last, "RESET default_transaction_read_only", "old.yml up")


def test_refuse_an_unsupported_compose_version(run: Run) -> None:
    run(case="oldcompose", error="2.26.0")
    assert " stop" not in run.last and "volume create" not in run.last


def test_release_of_replaced_legacy_identifier_is_refused(run: Run) -> None:
    run()
    run(case="changedid", error="identifier", mode="release")
    assert "RESET " not in run.last


def test_config_parser_cannot_start_from_another_image(run: Run) -> None:
    run(case="wrong-parser", error="image")
    assert "start -a" not in run.last and " stop" not in run.last


def test_migration_container_image_is_checked_before_it_runs(run: Run) -> None:
    run(case="wrong-migration", error="image")
    assert "RENAME" not in run.last and "migration" in run.last


def test_target_accepts_only_its_own_mount_and_image(run: Run) -> None:
    run(fail="renamed")
    containers = run.data_now["containers"]
    containers[TGT]["Image"] = "sha256:" + "e" * 64
    run.change(containers=containers)
    run("release", error="foreign target")
    assert "RESET " not in run.last


def test_bound_migration_uses_only_the_configured_read_only_legacy_mount(run: Run) -> None:
    run(case="legacy-mount")
    migration = next(line for line in run.log.splitlines() if "app.kernel.db.migrate" in line)
    assert "book_pgdata:/legacy-pgdata:ro" in migration
    assert "book_models:" not in migration and "book_archives:" not in migration


def test_refuse_a_different_guard_volume_before_stop(run: Run) -> None:
    run(case="wrong-guard", error="legacy")
    assert " stop" not in run.log


def test_status_declares_a_missing_offline_record(run: Run) -> None:
    run(fail="dump")
    result = subprocess.run(  # noqa: S603
        ["bash", str(TOOL), "status"],  # noqa: S607
        cwd=run.home,
        env={"PATH": f"{run.bin}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1 and "offline evidence missing" in result.stdout


@pytest.mark.parametrize(
    "case", ["changed-runtime", "changed-user", "changed-archive", "changed-port"]
)
def test_resume_release_revalidates_resolved_bindings(run: Run, case: str) -> None:
    run()
    run("release", case=case, error="binding")
    assert "RESET " not in run.last and "chown" not in run.last


def test_resume_release_keeps_legacy_until_offline_evidence(run: Run) -> None:
    run()
    run("release", fail="release-commit")
    run("release")
    assert run.data_now["release_evidence_before_stop"]


def test_resume_return_rejects_replaced_marker(run: Run) -> None:
    run()
    run("return-to-17", fail="returned")
    run.change(dbs={"book": run.data_now["dbs"]["book"].replace("returned", "promoted")})
    run("return-to-17", error="marker mismatch")
    assert "RESET " not in run.last


def test_resume_migration_after_source_change_rebuilds(run: Run) -> None:
    run(env={"PROMOTE": "no"}, error="word")
    run.change(redo="0/02")
    run()
    order(run.last, "pg_dump --format", "dropdb", "pg_restore --exit", "RENAME TO")


def test_resume_interrupted_redump_cannot_accept_previous_dump(run: Run) -> None:
    run(fail="dump")
    run.change(redo="0/03")
    run(case="late", error="jobs")
    run(case="ok")
    assert "pg_dump --format" in run.last


def test_resume_stopped_target_checks_pid(run: Run) -> None:
    run(fail="renamed")
    containers = run.data_now["containers"]
    containers[TGT]["State"]["Running"] = False
    run.change(containers=containers)
    run(case="target-pid", error="postmaster.pid")
    assert "start " + TGT not in run.last


def test_resume_source_pid_blocks_maintenance(run: Run) -> None:
    run(case="legacy-pid", error="postmaster.pid")
    assert "--name " + LEG not in run.last


def test_resume_handover_pid_blocks_chown(run: Run) -> None:
    run()
    run("release", fail="handover-cluster")
    run("release", case="target-pid", error="postmaster.pid")
    assert "chown" not in run.last


def test_resume_never_releases_with_extra_target_holder(run: Run) -> None:
    run()
    run("release", case="target-attached", error="attached")
    assert "RESET " not in run.last


def test_resume_closes_binding_window_at_promotion(run: Run) -> None:
    run(case="replace-compose", error="binding")
    assert "RENAME TO" not in run.last


def test_resume_release_rechecks_source_online_before_reset(run: Run) -> None:
    run()
    run("release", case="online-change", error="control record changed")
    assert "stale " in run.data_now["dbs"]["book"] and "RESET " not in run.last


def test_resume_status_checks_compose_floor(run: Run) -> None:
    run(fail="dump")
    run("status", case="oldcompose", error="2.26.0")


def test_resume_requires_exclusive_target_before_any_admission(run: Run) -> None:
    run.change(owner="999")
    run(case="target-attached", error="attached")
    assert "old.yml stop" not in run.last


def test_resume_verification_reads_archived_novels(run: Run) -> None:
    run(case="archived")
    assert (run.work / "report").exists()


def test_resume_refuses_changed_database_in_explicit_url(run: Run) -> None:
    run(case="wrong-url", error="database")
    assert "old.yml stop" not in run.last


def test_resume_binds_both_urls_to_scratch_and_excludes_admin_from_verify(run: Run) -> None:
    run(case="urls")
    assert run.data_now["migrate_checked"] and run.data_now["verify_checked"]


@pytest.mark.parametrize("damage", ["missing", "corrupt"])
def test_restart_incomplete_migration_evidence_rebuilds(run: Run, damage: str) -> None:
    run(env={"PROMOTE": "no"}, error="word")
    migrated = run.work / "target-migrated.txt"
    if damage == "missing":
        migrated.unlink()
    else:
        migrated.write_text("changed")
    run()
    order(run.last, "dropdb", "pg_restore --exit", "RENAME TO")


def test_restart_refuses_untrusted_archive_even_with_local_manifest(run: Run) -> None:
    run(fail="dump")
    ref = run.work / "reference.list"
    import hashlib

    before = hashlib.sha256(ref.read_bytes()).hexdigest()
    ref.write_text(ref.read_text() + "; changed\n")
    manifest = run.work / "SHA256SUMS"
    manifest.write_text(
        manifest.read_text().replace(before, hashlib.sha256(ref.read_bytes()).hexdigest())
    )
    run(error="manifest")
    assert "pg_restore --exit" not in run.last


def test_restart_never_replaces_foreign_inspector(run: Run) -> None:
    run(fail="renamed")
    containers = run.data_now["containers"]
    containers[TGT]["Config"]["User"] = "999:999"
    run.change(containers=containers)
    run("release", error="user")
    assert "RESET " not in run.last


def test_restart_refuses_partial_return_during_handover(run: Run) -> None:
    run()
    run("return-to-17", case="reset-fails", error="docker exec")
    run.change(owner="mixed", case="ok")
    run("return-to-17", error="identity")
    assert "RESET " not in run.last


def test_restart_requires_current_admission_after_cluster_chown(run: Run) -> None:
    run.change(owner="999")
    run(fail="admission-parent")
    run.change(owner="1999")
    run(case="foreign", error="empty")
    assert "pg_restore --exit" not in run.last


def test_restart_missing_legacy_after_dump_cannot_create_new_volume(run: Run) -> None:
    run(fail="dump")
    run(case="lost-legacy", error="legacy")
    assert "pg_controldata" not in run.last


def test_restart_release_forbids_replaced_live_oid_after_stale(run: Run) -> None:
    stale(run)
    run.change(oid=2222)
    run("return-to-17", error="OID")
    assert "RESET " not in run.last


def test_restart_status_reports_scratch_marker_after_work_loss(run: Run) -> None:
    run(env={"PROMOTE": "no"}, error="word")
    lose(run)
    assert "migrated " in run("status")
    assert not run.work.exists()


def test_restart_denies_foreign_restore_marker_before_mutation(run: Run) -> None:
    run(fail="createdb")
    rid = "a" * 32
    run.change(dbs={**run.data_now["dbs"], "restore_" + rid: PREFIX + "bogus " + rid})
    run(error="foreign")
    assert "dropdb" not in run.last and "RENAME TO" not in run.last


def test_restart_refuses_provenance_change_during_return(run: Run) -> None:
    run()
    run("return-to-17", case="replace-old", error="binding")
    assert "old.yml up" not in run.last


def test_restart_refuses_target_space_below_floor(run: Run) -> None:
    run.change(owner="999")
    run(case="target-full", error="space")
    assert "old.yml stop" not in run.last


def test_restart_supports_empty_admission_without_live_database(run: Run) -> None:
    run.change(owner="999", dbs={})
    run()
    assert "RENAME TO" in run.last


def test_restart_refuses_root_compose_target(run: Run) -> None:
    run(case="root-target", error="configuration")
    assert "old.yml stop" not in run.last


def test_restart_rejects_mismatched_target_pgdata_before_stop(run: Run) -> None:
    run(case="bad-pgdata", error="configuration")
    assert "old.yml stop" not in run.last


def test_restart_rejects_unexpected_service_mount_before_stop(run: Run) -> None:
    run(case="extra-mount", error="configuration")
    assert "old.yml stop" not in run.last


def test_restart_rejects_unbound_previous_archive_before_stop(run: Run) -> None:
    run(case="different-archive", error="archives")
    assert "old.yml stop" not in run.last


@pytest.mark.parametrize("old", [True, False])
@pytest.mark.parametrize("role", ["app", "postgres", "migrate"])
def test_cutover_checks_running_compose_image_ids(run: Run, old: bool, role: str) -> None:
    run()
    run("return-to-17" if old else "release", case="wrong-up-" + role, error="image")
    assert "--network host" not in run.last


@pytest.mark.parametrize("case", ["invalid-driver", "wrong-login", "wrong-part", "wrong-password"])
def test_cutover_refuses_unusable_role_settings_before_stop(run: Run, case: str) -> None:
    run(case=case, error="configuration")
    assert "old.yml stop" not in run.last


def test_cutover_rechecks_return_marker_before_unlocking_on_restart(run: Run) -> None:
    run()
    run("return-to-17", case="reset-fails", error="docker exec")
    run.change(case="ok", dbs={"book": run.data_now["dbs"]["book"].replace("returned", "released")})
    run("return-to-17", error="released")
    assert "RESET " not in run.last


def test_cutover_rechecks_online_source_identifier_before_unlock(run: Run) -> None:
    run()
    run("return-to-17", case="wrong-online-major", error="major")
    assert "RESET " not in run.last


def test_cutover_never_releases_scratch_with_drifted_marker(run: Run) -> None:
    run(case="lost-decision", error="marker")
    assert "RENAME TO" not in run.last


def test_cutover_binds_target_system_id_after_online_replacement(run: Run) -> None:
    run()
    run("release", case="changed-live-target", error="identifier")
    assert "RESET " not in run.last


def test_cutover_rejects_an_existing_restore_process(run: Run) -> None:
    run(fail="createdb")
    run(case="active-restore", error="restore process")
    assert "pg_restore --exit" not in run.last


def test_cutover_rejects_missing_marker_but_preserves_foreign_db(run: Run) -> None:
    run(env={"PROMOTE": "no"}, error="word")
    run.change(dbs={**run.data_now["dbs"], scratch(run): ""}, case="tables")
    run(error="foreign")
    assert "dropdb" not in run.last


def test_fix1_leftover_cannot_rebind_dump(run: Run) -> None:
    run()
    run("release", case="abort-release", error="docker exec")
    assert LEG in run.data_now["containers"]
    run.change(redo="0/44", case="ok")
    run("release", error="control record changed")
    assert "stale " in run.data_now["dbs"]["book"]
    assert "LEGACY_REDO=0/01" in run.state.read_text()
    assert "RESET " not in run.last


@pytest.mark.parametrize("stage", ["stale", "returned"])
def test_fix2_rejects_foreign_predecessor(run: Run, stage: str) -> None:
    run()
    run.change(dbs={"book": PREFIX + stage + " " + "f" * 32 + " 20260201T000000000000Z"})
    run(error="run mismatch")
    assert "RENAME TO" not in run.last and "pg_dump" not in run.last


def test_fix2_rechecks_predecessor_oid_after_dump(run: Run) -> None:
    stale(run)
    run(fail="dump")
    run.change(oid=2222)
    run(error="predecessor")
    assert "RENAME TO" not in run.last


@pytest.mark.parametrize("step", [3, 4, 5])
def test_fix3_late_return_needs_live_marker(run: Run, step: int) -> None:
    run()
    case = {3: "abort-up", 4: "abort-read", 5: "ok"}[step]
    run("return-to-17", case=case, error="docker" if step < 5 else "")
    assert f"RETURN_STEP={step}" in run.state.read_text()
    run.change(case="ok", dbs={"book": run.data_now["dbs"]["book"].replace("returned", "released")})
    run("return-to-17", error="released")
    assert "old.yml up" not in run.last


def test_fix3_return_marker_without_step_cannot_begin_upgrade(run: Run) -> None:
    run()
    run.change(dbs={"book": run.data_now["dbs"]["book"].replace("promoted", "returned")})
    run(error="return step")
    assert "pg_dump" not in run.last


@pytest.mark.parametrize("kind", ["symlink", "existing", "fifo"])
def test_fix4_lock_never_follows_or_truncates(run: Run, kind: str) -> None:
    env = run.home / ".env"
    before = env.read_bytes()
    lock = run.home / ".narrare-pg19-upgrade.lock"
    if kind == "symlink":
        lock.symlink_to(env)
    elif kind == "existing":
        lock.write_text("held")
    else:
        os.mkfifo(lock)
    fd = None
    if kind == "fifo":
        fd = os.open(lock, os.O_RDONLY | os.O_NONBLOCK)
    try:
        p = subprocess.run(  # noqa: S603
            ["bash", str(TOOL), "status"],  # noqa: S607
            cwd=run.home,
            env={"PATH": f"{run.bin}:{os.environ['PATH']}"},
            capture_output=True,
            timeout=5,
        )
    finally:
        if fd is not None:
            os.close(fd)
    assert env.read_bytes() == before
    if kind == "existing":
        assert lock.read_text() == "held"
        assert "compose version --short" in run.log
    else:
        assert b"lock" in p.stderr


@pytest.mark.parametrize("cut", ["state.env", "SHA256SUMS", ".tar", ".narrare-pg19-upgrade.run"])
def test_fix5_crash_at_release_replacement(run: Run, cut: str) -> None:
    run()
    (run.bin / "sitecustomize.py").write_text("""
import os
from pathlib import Path
replace=os.replace
def interrupt(src,dst,*args,**kwargs):
    replace(src,dst,*args,**kwargs)
    released="released " in Path("docker.json").read_text()
    if released and Path(dst).name.endswith(os.environ["CUT"]):
        os._exit(73)
os.replace=interrupt
""")
    result = subprocess.run(  # noqa: S603
        ["bash", str(TOOL), "release"],  # noqa: S607
        cwd=run.home,
        env={"PATH": f"{run.bin}:{os.environ['PATH']}", "PYTHONPATH": str(run.bin), "CUT": cut},
        capture_output=True,
        timeout=20,
    )
    assert result.returncode == 73
    assert TGT in run.data_now["containers"]
    if cut == ".tar":
        shutil.rmtree(run.work)
    run("release")
    assert run.data_now["owner"] == "999" and "RELEASED_UTC=" in run.state.read_text()
    assert "RESET " not in run.last


@pytest.mark.parametrize("field", ["Destination", "RW", "Env", "User"])
def test_fix6_legacy_identity(run: Run, field: str) -> None:
    run(fail="dump")
    leftover(run, LEG)
    c = run.data_now["containers"]
    if field in ("Destination", "RW"):
        c[LEG]["Mounts"][0][field] = False
    else:
        c[LEG]["Config"][field] = ["PGDATA=/elsewhere"] if field == "Env" else "0:0"
    run.change(containers=c)
    run(error="maintenance")
    assert "stop " + LEG not in run.last


@pytest.mark.parametrize("case", ["duplicate-label", "late-holder"])
def test_fix6_check_label_and_late_holder(run: Run, case: str) -> None:
    run(case=case, error="legacy")
    assert "pg_dump --format" not in run.last


@pytest.mark.parametrize(
    "case",
    [
        "alias-pgdata",
        "alias-pgdata19",
        "alias-models",
        "alias-archives",
        "no-guard",
        "extra-service",
    ],
)
def test_fix7_compose_isolation(run: Run, case: str) -> None:
    run(case=case, error="configuration")
    assert "old.yml stop" not in run.last


@pytest.mark.parametrize("case", ["enum", "operator"])
def test_fix8_public_objects_prevent_admission(run: Run, case: str) -> None:
    run.change(owner="999")
    run(case=case, error="empty")
    assert "chown" not in run.last


def test_fix8_completed_admission_not_authority_to_chown_again(run: Run) -> None:
    run.change(owner="999")
    run(fail="createdb")
    run.change(owner="mixed", containers={})
    run(error="admission")
    assert "chown" not in run.last


def test_fix9_large_leftover_is_removed_after_size_refusal(run: Run) -> None:
    run(fail="dump")
    leftover(run, LEG)
    run.change(size=5368709121)
    run(error="5 GiB")
    order(run.last, "pg_database_size", "stop " + LEG, "rm " + LEG)
    assert LEG not in run.data_now["containers"]


def test_fix9_size_precedes_each_legacy_stop(run: Run) -> None:
    run(fail="dump")
    leftover(run, LEG)
    run()
    order(run.last, "pg_database_size", "stop " + LEG)


@pytest.mark.parametrize("kind", ["run", "id", "oid", "state", "marker"])
def test_fix10_status_detects_running_contradictions(run: Run, kind: str) -> None:
    run()
    if kind == "run":
        run.change(dbs={"book": PREFIX + "promoted " + "a" * 32 + " 20260201T000000000000Z"})
    elif kind == "marker":
        run.change(dbs={"book": ""})
    elif kind == "state":
        run.state.write_text("invalid")
    else:
        run.change(**{kind: 3456})
    run("status", error="unclear")
    assert "stop " not in run.last and "chown" not in run.last


@pytest.mark.parametrize("kind", ["manifest", "id", "path"])
def test_fix10_status_offline_validates_evidence(run: Run, kind: str) -> None:
    import hashlib

    run()
    run("release", fail="handover-cluster")
    shutil.rmtree(run.work)
    if kind == "manifest":
        pointer = run.home / ".narrare-pg19-upgrade.run"
        package = next(run.proof.glob("*.tar"))
        before = hashlib.sha256(package.read_bytes()).hexdigest()
        package.write_bytes(package.read_bytes().replace(b"abc123", b"abcdef"))
        pointer.write_text(
            pointer.read_text().replace(before, hashlib.sha256(package.read_bytes()).hexdigest())
        )
    if kind == "id":
        run.change(id=333)
    run("status", extra=["--evidence-dir", str(run.bin)] if kind == "path" else (), error="unclear")
    assert not run.work.exists()


@pytest.mark.parametrize("cut", ["before", "after"])
def test_fix11_sigterm_leaves_no_env_or_temporary_secret(run: Run, cut: str) -> None:
    (run.bin / "sitecustomize.py").write_text("""
import os,signal
from pathlib import Path
replace=os.replace
def interrupt(src,dst,*args,**kwargs):
    if Path(dst).name=="recovery.env":
        if os.environ["CUT"]=="after":replace(src,dst,*args,**kwargs)
        os.kill(os.getpid(),signal.SIGTERM)
    return replace(src,dst,*args,**kwargs)
os.replace=interrupt
""")
    run(env={"PYTHONPATH": str(run.bin), "CUT": cut}, error="interrupted")
    assert not list(run.work.glob("*.env")) or list(run.work.glob("*.env")) == [run.state]
    assert all(b"=secret" not in file.read_bytes() for file in run.work.iterdir())


@pytest.mark.parametrize("name", ["state.env", "SHA256SUMS"])
def test_fix11_invalid_evidence_still_cleans_secrets(run: Run, name: str) -> None:
    run(fail="dump")
    (run.work / name).write_text("corrupt")
    private = run.work / "migration.env"
    private.write_text("hidden")
    run(error="state")
    assert not private.exists()


@pytest.mark.parametrize(
    "line",
    [
        "POSTGRES_PASSWORD: hidden",
        "- NARRE_DB_PASSWORD=hidden",
        "NARRE_SECRET_KEY: 'secret'",
        "NARRE_LLM_API_KEY: ${KEY:-hidden}",
        "url: postgresql+asyncpg://admin:hidden@postgres/book",
    ],
)
def test_fix11_plaintext_previous_not_archived(run: Run, line: str) -> None:
    (run.home / "old.yml").write_text(line)
    run(error="credential")
    assert not list(run.proof.iterdir())


def test_fix11_compose_variable_references_allowed(run: Run) -> None:
    (run.home / "old.yml").write_bytes(
        (TOOL.parents[1] / "docker-compose.release.yml").read_bytes()
    )
    run(fail="dump")


@pytest.mark.parametrize("flag", ["--min-free-bytes", "--min-dump-free-bytes"])
def test_fix12_negative_floor_rejected(run: Run, flag: str) -> None:
    run(extra=[flag, "-1"], error="negative")
    assert not run.log


def test_fix12_missing_app_binding_no_traceback(run: Run) -> None:
    run()
    lose(run)
    (run.home / ".env").write_text("OTHER=1")
    run("status", error="NARRE_IMAGE")


def test_fix12_single_line_refusal_even_for_untrusted_data(run: Run) -> None:
    (run.bin / "sitecustomize.py").write_text("""
import os
def fail(*args,**kwargs):
    raise OSError("failure\\nsecret")
os.replace=fail
""")
    run(env={"PYTHONPATH": str(run.bin)}, error="invalid")


@pytest.mark.parametrize("kind", ["column", "constraint"])
def test_fix13_catalog_drifts_refuse_real_cli(run: Run, kind: str) -> None:
    run(case="drift-" + kind, error="fingerprint mismatch: " + kind)
    assert "RENAME TO" not in run.last
    assert "attname,attnotnull,format_type" in run.last
    assert "pg_get_constraintdef(oid)" in run.last and "contype<>'n'" in run.last
    assert "column|novels|title|t|text" in (run.work / "source.txt").read_text()
    assert "constraint|novels|ck_title|c|t|t|CHECK" in (run.work / "target.txt").read_text()


def test_fix13_restore_executes_with_verified_list(run: Run) -> None:
    run()
    actual = next(
        line.split() for line in run.log.splitlines() if "pg_restore --exit-on-error" in line
    )
    assert "--no-acl" in actual and "--no-owner" in actual and "--single-transaction" in actual
    assert actual[actual.index("-L") + 1] == run.data_now["list_path"]
    assert run.data_now["list_body"] == "".join(run.data_now["toc"].splitlines(keepends=True)[3:])


@pytest.mark.parametrize("stage", ["lost-id", "rm-failure"])
def test_fix13_cleanup_survives_partial_docker_runs(
    monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    seen: list[list[str]] = []

    def invoke(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        seen.append(args)
        if args[1] == "run" and stage == "lost-id":
            raise subprocess.CalledProcessError(1, args)
        if args[1] == "inspect":
            raise subprocess.CalledProcessError(1, args)
        if args[1] == "rm" and stage == "rm-failure":
            raise subprocess.CalledProcessError(1, args)
        raw = (
            b"own-id"
            if args[1] == "run" or ("ls" in args and any("label=" in a for a in args))
            else b""
        )
        return subprocess.CompletedProcess(args, 0, raw, b"")

    monkeypatch.setattr(subprocess, "run", invoke)
    with pytest.raises((subprocess.CalledProcessError, AssertionError, RuntimeError)):
        prepared_restore_matrix()
    assert any(a[1] == "rm" and "own-id" in a for a in seen)
    for kind in ("container", "volume", "network"):
        assert any(a[1:3] == [kind, "ls"] and any(v.startswith("name=") for v in a) for a in seen)


@pytest.mark.parametrize("kind", ["replacement", "unpromoted"])
def test_v3_1_no_release_evidence_without_promoted_identity(run: Run, kind: str) -> None:
    if kind == "replacement":
        run()
        run("release", fail="release-commit")
        run.change(oid=888)
    else:
        run(env={"PROMOTE": "no"}, error="word")
        rid = scratch(run).removeprefix("restore_")
        run.change(dbs={"book": PREFIX + "released " + rid + " 20260201T000000000000Z"})
    run("release", error="OID" if kind == "replacement" else "promotion")
    assert "RELEASED_UTC=" not in run.state.read_text()
    assert "chown" not in run.last and TGT in run.data_now["containers"]


def test_v3_2_resume_after_return_comment_before_step(run: Run) -> None:
    run()
    run("return-to-17", case="abort-return-comment", error="docker exec")
    marker = run.data_now["dbs"]["book"]
    assert "returned " in marker and "RETURN_STEP=" not in run.state.read_text()
    run(case="ok", error="return step")
    run("return-to-17")
    assert run.data_now["dbs"]["book"] == marker and "RETURN_STEP=5" in run.state.read_text()
    order(run.last, "RESET default_transaction_read_only", "old.yml up")


@pytest.mark.parametrize(
    "cut",
    ["previous.yml", "reference.list", "source.txt", "target.txt", "target-migrated.txt", "report"],
)
def test_v3_3_phase_files_publish_under_journal(run: Run, cut: str) -> None:
    (run.bin / "sitecustomize.py").write_text("""
import os
from pathlib import Path
replace=os.replace
def interrupt(src,dst,*args,**kwargs):
    replace(src,dst,*args,**kwargs)
    if Path(dst).parent.name=="pg19-upgrade" and Path(dst).name==os.environ["CUT"]:
        os._exit(73)
os.replace=interrupt
""")
    p = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "bash",
            str(TOOL),
            "upgrade",
            "--previous-compose",
            "old.yml",
            "--app-image",
            APP,
            "--previous-image",
            OLD,
            "--evidence-dir",
            str(run.proof),
        ],
        cwd=run.home,
        env={
            "PATH": f"{run.bin}:{os.environ['PATH']}",
            "PYTHONPATH": str(run.bin),
            "PROMOTE": "promote",
            "CUT": cut,
        },
        capture_output=True,
        timeout=20,
    )
    assert p.returncode == 73
    assert (run.home / ".narrare-pg19-upgrade.pending").exists()
    run()
    assert (run.work / "report").exists() and "promoted " in run.data_now["dbs"]["book"]
    assert run.log.count("pg_dump --format") == 1


def test_v3_4_source_changed_after_held_online_check(run: Run) -> None:
    run()
    run("release", case="abort-release", error="docker exec")
    run("release", case="post-remove-change", error="control record changed")
    assert "stale " in run.data_now["dbs"]["book"]
    assert "RESET " not in run.last and "chown" not in run.last
    state = run.state.read_text()
    assert "LEGACY_REDO=0/01" in state and "DUMP_REDO=0/01" in state
    order(run.last, "pg_controldata", "rm " + LEG, "pg_controldata", "stale ")


@pytest.mark.parametrize("key", ["DUMP_REDO", "DUMP_CHECKPOINT"])
def test_v3_4_dump_fields_decide_over_later_records(key: str) -> None:
    job = module().Upgrade(types.SimpleNamespace(mode="release", work_dir="work"))
    job.record = {"LEGACY_SYSTEM_ID": "1", "LEGACY_REDO": "0/02", "LEGACY_CHECKPOINT": "aa"}
    job.s = {**job.record, "DUMP_REDO": "0/02", "DUMP_CHECKPOINT": "aa"}
    assert job.unchanged()
    job.s[key] = "different"
    assert not job.unchanged()


@pytest.mark.parametrize("size", [5368709121, 10000])
def test_v3_5_stopped_source_precedes_every_stop(run: Run, size: int) -> None:
    run.change(stopped=True, size=size)
    if size > 5368709120:
        run(error="5 GiB")
        order(run.last, "pg_database_size", "stop " + LEG, "rm " + LEG)
        assert LEG not in run.data_now["containers"]
        assert "pg_dump" not in run.last and "RESET default_transaction_read_only" not in run.last
    else:
        run(fail="dump")
        order(run.last, "pg_database_size", "stop " + LEG)
    assert "old.yml stop" not in run.last


def test_v4_repeated_abort_preserves_promotion_evidence(run: Run) -> None:
    run(cut="promote/promoted#1:after")
    assert "PROMOTED_UTC=" not in run.state.read_text()
    run("return-to-17", cut="rollback/returned#1:after")
    run("return-to-17")
    assert "PROMOTED_UTC=" in run.state.read_text()
    assert "RETURN_STEP=5" in run.state.read_text()
    order(run.last, "RESET default_transaction_read_only", "old.yml up")


def relocate(run: Run) -> None:
    shutil.rmtree(run.work)
    run.proof = run.proof.rename(run.proof.with_name("relocated"))


@pytest.mark.parametrize("mode", ["return-to-17", "release", "upgrade"])
def test_relocated_package_replaces_missing_work(run: Run, mode: str) -> None:
    run()
    relocate(run)
    run(mode)
    pointer = run.home / ".narrare-pg19-upgrade.run"
    assert f"EVIDENCE={run.proof}\n" in pointer.read_text()
    assert (run.work / "report").exists()
    if mode != "upgrade":
        check_decision(run, mode)
    check_package(run)


def test_relocated_package_replays_without_path_after_two_interruptions(run: Run) -> None:
    run()
    relocate(run)
    run("return-to-17", cut="load/.narrare-pg19-upgrade.pending#1:after")
    run("return-to-17", use_pointer=True, cut="load/state.env#1:after")
    run("return-to-17", use_pointer=True)
    assert "RETURN_STEP=5" in run.state.read_text()
    assert not (run.home / ".narrare-pg19-upgrade.pending").exists()
    check_package(run)


def test_missing_original_path_can_be_corrected_after_journaling(run: Run) -> None:
    run()
    shutil.rmtree(run.work)
    run("return-to-17", cut="load/.narrare-pg19-upgrade.pending#1:after")
    run.proof = run.proof.rename(run.proof.with_name("relocated"))
    run("return-to-17", cut="load/state.env#1:after")
    run("return-to-17", use_pointer=True)
    assert "RETURN_STEP=5" in run.state.read_text()


@pytest.mark.parametrize("kind", ["archive", "manifest", "foreign", "symlink"])
def test_relocation_verifies_package_before_publishing_path(run: Run, kind: str) -> None:
    run()
    relocate(run)
    package = next(run.proof.glob("*.tar"))
    pointer = run.home / ".narrare-pg19-upgrade.run"
    if kind == "symlink":
        package.symlink_to(package.rename(run.bin / "other.tar"))
    elif kind == "foreign":
        other = "e" * 32
        run_id = package.stem.split("-")[-1]
        package.rename(run.proof / package.name.replace(run_id, other))
        pointer.write_text(pointer.read_text().replace(run_id, other))
    else:
        before = hashlib.sha256(package.read_bytes()).hexdigest()
        package.write_bytes(package.read_bytes().replace(b"abc123", b"abcdef"))
        if kind == "manifest":
            after = hashlib.sha256(package.read_bytes()).hexdigest()
            pointer.write_text(pointer.read_text().replace(before, after))
    original = pointer.read_bytes()
    run("return-to-17", error="package")
    assert pointer.read_bytes() == original
    assert not (run.home / ".narrare-pg19-upgrade.pending").exists()
    assert not run.work.exists()
    assert "RESET " not in run.last and " up " not in run.last


def test_v4_package_recovery_repeats_after_partial_state_publication(run: Run) -> None:
    run()
    shutil.rmtree(run.work)
    run("return-to-17", cut="load/state.env#1:after")
    run("return-to-17")
    assert "RETURN_STEP=5" in run.state.read_text()
    check_package(run)


def test_v4_package_recovery_ignores_an_unjournaled_successor_archive(run: Run) -> None:
    run()
    run("return-to-17", cut="rollback/.narrare-pg19-upgrade.pending#1:before")
    assert next(run.proof.glob("*.pending")).is_file()
    shutil.rmtree(run.work)
    run("return-to-17")
    assert "RETURN_STEP=5" in run.state.read_text()
    check_package(run)


@pytest.mark.parametrize("cut", ["run-target", "stop-target"])
def test_v4_admission_removes_its_interrupted_uid_999_inspector(run: Run, cut: str) -> None:
    run.change(owner="999")
    run(cut=f"switch/{cut}#1:after")
    assert run.data_now["containers"][TGT]["Config"]["User"] == "999:999"
    run()
    assert "promoted " in run.data_now["dbs"]["book"]
    order(run.last, "rm " + TGT, "--user 999:999 --label", "chown 1999:1999 19")


@pytest.mark.parametrize(
    "binding", ["run", "network", "restart", "image", "mount", "owner", "holder"]
)
def test_v4_does_not_remove_an_unbound_inspector(run: Run, binding: str) -> None:
    run.change(owner="999")
    run(cut="switch/run-target#1:after")
    containers = run.data_now["containers"]
    obj = containers[TGT]
    match binding:
        case "run":
            obj["Config"]["Labels"]["narrare.pg19-upgrade.inspection"] = "0" * 32
        case "network":
            obj["HostConfig"]["NetworkMode"] = "bridge"
        case "restart":
            obj["HostConfig"]["RestartPolicy"]["Name"] = "unless-stopped"
        case "image":
            obj["Image"] = "sha256:" + "e" * 64
        case "mount":
            obj["Mounts"][0]["RW"] = False
        case "owner":
            run.change(owner="1999")
        case "holder":
            run.change(case="target-attached")
        case _:
            raise AssertionError(binding)
    run.change(containers=containers)
    run(error="target" if binding != "network" and binding != "mount" else "maintenance")
    assert "stop " + TGT not in run.last and "rm " + TGT not in run.last


def test_v4_oversize_refusal_leaves_an_exit_on_next_call(run: Run) -> None:
    run.change(stopped=True, size=5368709121)
    for _ in range(2):
        run(error="5 GiB")
        order(run.last, "pg_database_size", "stop " + LEG, "rm " + LEG)
        assert LEG not in run.data_now["containers"]
    assert "old.yml stop" not in run.log and "pg_dump" not in run.log


@pytest.mark.parametrize("operation", ["stop-legacy", "rm-legacy"])
@pytest.mark.parametrize("edge", ["before", "after"])
def test_v4_oversize_cleanup_is_restartable(run: Run, operation: str, edge: str) -> None:
    run.change(stopped=True, size=5368709121)
    run(cut=f"quiesce/{operation}#1:{edge}")
    run(error="5 GiB")
    assert LEG not in run.data_now["containers"]
    assert "old.yml stop" not in run.log and "pg_dump" not in run.log


@pytest.mark.parametrize("cut", ["", "read-only-default", "stop-legacy", "rm-legacy"])
def test_oversize_stale_source_can_return_after_cleanup_interruptions(run: Run, cut: str) -> None:
    run()
    run.change(redo="0/22", size=5368709121, stopped=True)
    run("release", error="control record changed")
    assert "stale " in run.data_now["dbs"]["book"]
    if cut:
        run("return-to-17", cut=f"rollback/{cut}#1:after")
        assert "RETURN_STEP=2" in run.state.read_text()
    run("return-to-17")
    assert "RETURN_STEP=5" in run.state.read_text()
    assert LEG not in run.data_now["containers"]
    order(run.last, "RESET default_transaction_read_only", "rm " + LEG, "old.yml up")
    check_decision(run, "return-to-17")
    run(error="5 GiB")
    assert "old.yml stop" not in run.last and "pg_dump" not in run.last


def test_v4_stale_diagnostic_does_not_claim_user_data_changed(run: Run) -> None:
    run()
    run.change(redo="0/22")
    run("release", error="control record changed; user data changes are unverified")


def test_v4_restore_commit_before_comment_rebuilds_bound_scratch(run: Run) -> None:
    run(cut="restore/restore-transaction#1:after")
    db = scratch(run)
    assert "scratch " in run.data_now["dbs"][db]
    run()
    order(run.last, "dropdb -U admin " + db, "createdb", "pg_restore --exit-on-error")
    assert "promoted " in run.data_now["dbs"]["book"]


@pytest.mark.parametrize("operation", ["restore-role", "restore-grants"])
@pytest.mark.parametrize("edge", ["before", "after"])
def test_v4_restore_runtime_acl_resumes(run: Run, operation: str, edge: str) -> None:
    toc = run.data_now["toc"] + "11; 0 42 ACL public TABLE novels admin\n"
    run.change(toc=toc)
    run(case="restore-acl", cut=f"restore/{operation}#1:{edge}")
    run()
    assert "promoted " in run.data_now["dbs"]["book"]
    assert "runtime=arwd/admin" in (run.work / "target.txt").read_text()


@pytest.mark.parametrize("edge", ["before", "after"])
@pytest.mark.parametrize(
    "transition", ["identify-cleanup", "restart-19", "retry-restore", "new-run", "stale"]
)
def test_v4_interruption_alternate_paths(run: Run, edge: str, transition: str) -> None:
    match transition:
        case "identify-cleanup":
            run(cut="quiesce/run-legacy#1:after")
            run(cut=f"identify/stop-legacy#1:{edge}")
        case "restart-19":
            run(fail="renamed")
            containers = run.data_now["containers"]
            containers[TGT]["State"]["Running"] = False
            run.change(containers=containers)
            run(cut=f"probe/start-target#1:{edge}")
        case "retry-restore":
            run(fail="createdb")
            run(env={"PG19_MUTATE_AFTER_RESTORE": "1"}, cut=f"restore/discarded#1:{edge}")
        case "new-run":
            stale(run)
            run(cut=f"switch/abandoned#1:{edge}")
        case "stale":
            run()
            run.change(redo="0/22")
            run("release", cut=f"release/stale#1:{edge}")
            error = "control record changed" if edge == "before" else "cannot release stale"
            run("release", error=error)
        case _:
            raise AssertionError(transition)
    run()
    assert "promoted " in run.data_now["dbs"]["book"]
    assert LEG not in run.data_now["containers"]


def check_decision(run: Run, mode: str) -> None:
    state = dict(line.split("=", 1) for line in run.state.read_text().splitlines())
    release = mode == "release"
    decision = "released" if release else "returned"
    timestamp = state[decision.upper() + "_UTC"]
    marker = f"{PREFIX}{decision} {state['RUN_ID']} {timestamp}"
    owner = "999" if release else "1999"
    stack = "docker-compose.release.yml" if release else "old.yml"
    if not release:
        assert state["RETURN_STEP"] == "5"
    data = run.data_now
    assert data["dbs"]["book"] == marker
    assert data["parent"] == data["owner"] == owner
    assert data["defaults"]["17"]["book"] is release
    assert data["defaults"]["19"]["book"] is (not release)
    assert not {LEG, TGT}.intersection(data["containers"])
    assert data["up"] == stack
    # A retry cannot mask an early or unsafe first start.
    assert data["starts"]
    for start in data["starts"]:
        assert start == {
            "stack": stack,
            "marker": marker,
            "parent": owner,
            "owner": owner,
            "legacy_read_only": release,
            "target_read_only": not release,
            "maintenance": [],
            "evidence": timestamp if release else "3",
        }


# The listed sites are mandatory for their scenario. Each observed occurrence,
# including additional files copied by a later commit, becomes its own cell.
INTERRUPTION_MATRIX = {
    "upgrade": (
        "upgrade",
        "fresh/previous.yml quiesce/stop-old.yml quiesce/run-legacy quiesce/read-only-default "
        "quiesce/dump-partial quiesce/narrare.dump quiesce/source.txt "
        "quiesce/reference.list quiesce/stop-legacy "
        "switch/create-volume switch/ownership switch/run-target restore/createdb "
        "restore/scratch restore/restore-list restore/restore-transaction "
        "restore/remove-restore-list "
        "restore/restored restore/target.txt "
        "migrate/migrating migrate/start-migrate migrate/target-migrated.txt migrate/migrated "
        "promote/promoted promote/state.env verify/run-verify verify/stop-verify verify/report",
    ),
    "admission": (
        "upgrade",
        "switch/run-target switch/stop-target switch/rm-target switch/ownership",
    ),
    "release": (
        "release",
        "release/run-legacy release/released release/state.env release/stop-legacy "
        "release/rm-legacy release/stop-target release/rm-target release/ownership "
        "release/up-docker-compose.release.yml",
    ),
    "return": (
        "return-to-17",
        "rollback/returned rollback/stop-target rollback/rm-target "
        "rollback/stop-docker-compose.release.yml rollback/run-legacy "
        "rollback/read-only-default rollback/stop-legacy rollback/rm-legacy rollback/up-old.yml",
    ),
    "lost-package": ("return-to-17", "load/state.env load/SHA256SUMS load/source.txt load/report"),
}

# Each cell still spawns the full CLI for the cut and retry. Distribute all
# observed cells so a pytest node stays within the normal test timeout.
MATRIX_SHARDS = {"upgrade": 14, "admission": 16, "release": 4, "return": 9, "lost-package": 10}


@pytest.mark.parametrize(
    ("scenario", "shard"),
    [
        pytest.param(scenario, shard, id=f"{scenario}-{shard + 1}")
        for scenario, shards in MATRIX_SHARDS.items()
        for shard in range(shards)
    ],
)
@pytest.mark.parametrize("edge", ["before", "after"])
def test_v4_interruption_matrix(
    run: Run, tmp_path: Path, scenario: str, shard: int, edge: str
) -> None:
    mode, required = INTERRUPTION_MATRIX[scenario]
    if scenario == "admission":
        run.change(owner="999")
    elif mode != "upgrade":
        run()
        for major in ("17", "19"):
            assert run.data_now["defaults"][major]["book"] is True
        if scenario == "lost-package":
            shutil.rmtree(run.work)

    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    install = snapshot / "install"
    install.mkdir()
    names = (
        "docker.json",
        "old.yml",
        "docker-compose.release.yml",
        run.work.name,
        ".narrare-pg19-upgrade.run",
        ".narrare-pg19-upgrade.pending",
    )
    for name in names:
        path = run.home / name
        if path.is_dir():
            shutil.copytree(path, install / name)
        elif path.exists():
            shutil.copyfile(path, install / name)
    shutil.copytree(run.proof, snapshot / "proof")

    run(mode, trace=True)
    trace = (run.home / "writes").read_text().splitlines()
    before = [cut.removesuffix(":before") for cut in trace if cut.endswith(":before")]
    after = [cut.removesuffix(":after") for cut in trace if cut.endswith(":after")]
    assert before == after and len(set(before)) == len(before)
    cuts = [f"{address}:{edge}" for address in before]
    sites = {cut.split("#")[0] for cut in cuts}
    assert set(required.split()) <= sites, sorted(set(required.split()) - sites)
    if scenario != "lost-package":
        assert {
            ".narrare-pg19-upgrade.run",
            ".narrare-pg19-upgrade.pending",
            "retire-journal",
            "SHA256SUMS",
            "pending-package",
            "package",
        } <= {site.split("/")[1] for site in sites}
    if mode == "return-to-17":
        assert sum(cut.startswith("rollback/state.env#") for cut in cuts) == 5
    shards = MATRIX_SHARDS[scenario]
    cells = cuts[shard::shards]
    assert 0 < len(cells) <= 10, (scenario, edge, shard, len(cuts), len(cells))
    print(f"{scenario} {edge} shard {shard + 1}/{shards}: {len(cells)}/{len(cuts)} cuts")

    failures: list[str] = []
    for cut in cells:
        for name in names:
            path = run.home / name
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
            source = install / name
            if source.is_dir():
                shutil.copytree(source, path)
            elif source.exists():
                shutil.copyfile(source, path)
        shutil.rmtree(run.proof)
        shutil.copytree(snapshot / "proof", run.proof)
        for leftover_file in run.home.glob(".pg19-write-*"):
            leftover_file.unlink()
        (run.home / "log").unlink()
        try:
            run(mode, cut=cut)
            run(mode)
            state = run.state.read_text()
            check_package(run)
            pointer = dict(
                line.split("=", 1)
                for line in (run.home / ".narrare-pg19-upgrade.run").read_text().splitlines()
            )
            for key, path in (
                ("STATE_SHA256", run.state),
                ("MANIFEST_SHA256", run.work / "SHA256SUMS"),
                ("PACKAGE_SHA256", next(run.proof.glob("*.tar"))),
            ):
                assert pointer[key] == "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
            if mode == "upgrade":
                assert "PROMOTED_UTC=" in state and "promoted " in run.data_now["dbs"]["book"]
                assert (run.work / "report").exists()
            else:
                check_decision(run, mode)
            assert LEG not in run.data_now["containers"]
        except (AssertionError, KeyError, OSError) as exc:
            failures.append(f"{cut}: {str(exc)[:320]}")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("user", ["999:999", "0:0"])
def test_v3_6_offline_release_never_removes_wrong_uid(run: Run, user: str) -> None:
    run()
    target = run.data_now["containers"][TGT]
    run("release", fail="handover-cluster")
    target["Config"]["User"] = user
    run.change(containers={TGT: target})
    run("release", error="user")
    assert "stop " + TGT not in run.last and "rm " + TGT not in run.last and "chown" not in run.last


def test_v3_7_status_lock_uses_unclear(run: Run) -> None:
    with (run.home / ".narrare-pg19-upgrade.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run("status", error="lock")


@pytest.mark.parametrize("mode", ["status", "upgrade"])
def test_v3_7_workdir_loop_no_traceback(run: Run, mode: str) -> None:
    loop = run.home / "loop"
    loop.symlink_to(loop)
    run(mode, extra=["--work-dir", "loop"], error="invalid")


def test_v3_7_constructor_resolution_error_is_one_line(run: Run) -> None:
    (run.bin / "sitecustomize.py").write_text("""
from pathlib import Path
original=Path.resolve
def fail(self,*args,**kwargs):
    if self.name=="pg19-upgrade":raise RuntimeError("symlink loop")
    return original(self,*args,**kwargs)
Path.resolve=fail
""")
    run("status", env={"PYTHONPATH": str(run.bin)}, error="invalid")


# Deliberately invoked by name outside pytest: these destructive integration
# probes require the two pinned images and a dedicated local Docker daemon.
def prepared_restore_matrix() -> None:
    import time
    import uuid

    tool = module()
    prefix = "pg19t4-" + uuid.uuid4().hex[:12]
    print(prefix)
    owned: dict[int, str] = {}

    def docker(*args: str, data: bytes | None = None) -> bytes:
        return subprocess.run(  # noqa: S603
            ["docker", *args],  # noqa: S607
            input=data,
            capture_output=True,
            check=True,
        ).stdout

    def sql(v: int, db: str, q: str, role: str = "postgres") -> str:
        return (
            docker(
                "exec",
                owned[v],
                "psql",
                "-XqAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                role,
                "-d",
                db,
                "-c",
                q,
            )
            .decode()
            .strip()
        )

    try:
        for v, digest in [
            (17, "b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd"),
            (19, "982950097fbc56a7e66f3e2a064d767c7421bd58cf879d9ea1e4be403e2bb837"),
        ]:
            mount = "/var/lib/postgresql" + ("/data" if v == 17 else "")
            owned[v] = (
                docker(
                    "run",
                    "--pull",
                    "never",
                    "--name",
                    prefix + "-" + str(v),
                    "--label",
                    "narrare.pg19-proof=" + prefix,
                    "--network",
                    "none",
                    "--tmpfs",
                    mount + ":size=384m",
                    "-e",
                    "POSTGRES_HOST_AUTH_METHOD=trust",
                    "-d",
                    "pgvector/pgvector@sha256:" + digest,
                )
                .decode()
                .strip()
            )
            meta = json.loads(docker("inspect", owned[v]))[0]
            assert (
                meta["HostConfig"]["NetworkMode"] == "none"
                and not meta["NetworkSettings"]["Ports"]
                and not meta["Mounts"]
            )
            for _ in range(40):
                try:
                    docker("exec", owned[v], "pg_isready", "-h", "127.0.0.1", "-U", "postgres")
                    break
                except subprocess.CalledProcessError:
                    time.sleep(1)
            print(v, owned[v], sql(v, "postgres", "show server_version"))
            sql(v, "postgres", "CREATE ROLE app LOGIN; CREATE ROLE runtime LOGIN")
        for src, dst in ((17, 17), (17, 19), (19, 19)):
            source = f"source{src}_{dst}"
            target = f"target{src}_{dst}"
            for v, db in [(src, source), (dst, target)]:
                owner = "app" if db == source else "postgres"
                sql(v, "postgres", f"CREATE DATABASE {db} OWNER {owner} TEMPLATE template0")
                if db == target:
                    sql(v, db, "GRANT USAGE,CREATE ON SCHEMA public TO app")
                    sql(v, db, f"GRANT CONNECT ON DATABASE {db} TO app")
                sql(
                    v,
                    db,
                    "CREATE EXTENSION pg_trgm; CREATE EXTENSION unaccent; CREATE EXTENSION vector",
                )
            sql(
                src,
                source,
                "CREATE TABLE novels(id int, title text); "
                "INSERT INTO novels VALUES (42,'book'); "
                "GRANT SELECT, INSERT, UPDATE, DELETE ON novels TO runtime",
                "app",
            )
            dump = docker(
                "exec",
                owned[src],
                "pg_dump",
                "--format=custom",
                "--no-owner",
                "-U",
                "app",
                "-d",
                source,
            )
            toc = docker("exec", "-i", owned[dst], "pg_restore", "--list", data=dump).decode()
            entries = [
                line.split(" ", 3)[3].strip()
                for line in toc.splitlines()
                if line and not line.startswith(";")
            ]
            assert sorted(entries) == sorted(
                ["EXTENSION - " + x for x in ("pg_trgm", "unaccent", "vector")]
                + ["COMMENT - EXTENSION " + x for x in ("pg_trgm", "unaccent", "vector")]
                + [
                    "TABLE public novels app",
                    "TABLE DATA public novels app",
                    "ACL public TABLE novels app",
                ]
            )
            filtered = tool.filter_toc(toc, toc)
            tool.restore_archive(owned[dst], "app", target, filtered, dump)
            assert sql(dst, target, "select * from novels", "app") == "42|book"
            assert (
                sql(
                    dst,
                    target,
                    "select pg_get_userbyid(relowner),"
                    "has_table_privilege('runtime','novels','select') "
                    "from pg_class where oid='novels'::regclass",
                )
                == "app|f"
            )
            sql(dst, target, "GRANT SELECT, INSERT, UPDATE, DELETE ON novels TO runtime", "app")
            assert sql(dst, target, "select * from novels", "runtime") == "42|book"
            print(src, dst, "app, --no-acl, -L, 9 -> 6; owner, row and runtime read verified")
        # Compose bootstrap owner plus the current runtime_split grant policy.
        # The target has no pre-created extensions. Compare before migration.
        source, target = "split_source", "split_target"
        for v, db in ((17, source), (19, target)):
            sql(v, "postgres", f"CREATE DATABASE {db} OWNER postgres TEMPLATE template0")
        sql(
            17,
            source,
            """
            CREATE ROLE runtime_split LOGIN;
            CREATE EXTENSION pg_trgm; CREATE EXTENSION unaccent; CREATE EXTENSION vector;
            CREATE TABLE novels(id int primary key, title text);
            CREATE TABLE scenes(id int, chapter_id int, position int, body text);
            CREATE TABLE jobs(status text);
            CREATE TABLE alembic_version(version_num text);
            CREATE TABLE notes(note_type varchar(16) NOT NULL CONSTRAINT ck_notes_ck_notes_note_type
                CHECK (note_type IN ('idea','concept','question','other')));
            CREATE TABLE voice_profiles(subject_kind varchar(16) NOT NULL
                CONSTRAINT ck_voice_profiles_subject_kind
                  CHECK (subject_kind IN ('author','character')));
            INSERT INTO novels VALUES(42,'book');
            INSERT INTO scenes VALUES(1,2,1,'prose');
            INSERT INTO jobs VALUES('done');
            INSERT INTO alembic_version VALUES('abc123');
            INSERT INTO notes VALUES('idea'); INSERT INTO voice_profiles VALUES('author');
            GRANT USAGE ON SCHEMA public TO runtime_split;
            GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO runtime_split;
            REVOKE INSERT,UPDATE,DELETE ON alembic_version FROM runtime_split;
            GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO runtime_split;
            ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
              GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO runtime_split;
            ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
              GRANT USAGE,SELECT ON SEQUENCES TO runtime_split;
            ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
              GRANT EXECUTE ON FUNCTIONS TO runtime_split;
        """,
        )
        job = tool.Upgrade(types.SimpleNamespace(mode="upgrade", work_dir="work"))
        job.target, job.source = owned[19], owned[17]
        job.user, job.db = "postgres", source
        job.cfg = {"RUNTIME": "runtime_split"}
        job.s = {"TARGET": target}
        original = job.fingerprint(job.source, source)
        expected = job.expected_objects(original)
        archive = docker(
            "exec",
            job.source,
            "pg_dump",
            "--format=custom",
            "--no-owner",
            "-U",
            job.user,
            "-d",
            source,
        )
        toc = docker("exec", "-i", job.target, "pg_restore", "--list", data=archive).decode()
        independent = (
            job.once(
                "-i",
                "--network",
                "none",
                "--name",
                prefix + "-list",
                "--label",
                "narrare.pg19-proof=" + prefix,
                "--tmpfs",
                "/var/lib/postgresql:size=32m",
                "pgvector/pgvector@sha256:" + digest,
                "pg_restore",
                "--list",
                data=archive,
            )
            + "\n"
        )
        assert tool.filter_toc(toc, independent)
        job.inventory(toc, original, expected)
        filtered = tool.filter_toc(toc, independent)
        tool.restore_archive(job.target, job.user, target, filtered, archive)
        job.runtime_grants(original)
        restored = job.fingerprint(job.target, target)
        assert not job.compare(original, restored)
        sql(19, target, "ALTER ROLE runtime_split LOGIN")
        assert sql(19, target, "select * from novels", "runtime_split") == "42|book"
        assert (
            sql(
                19, target, "select has_table_privilege('runtime_split','alembic_version','INSERT')"
            )
            == "f"
        )
        print(
            "17 -> 19 postgres, --no-acl, -L",
            len(expected),
            "->",
            len(expected) - 3,
            "fingerprints, owners, ACLs and runtime_split verified",
        )
    finally:
        # Docker may have created the named container before `run` failed to
        # return its ID. Only collect IDs carrying this invocation's label.
        ids = set(owned.values())
        failures: list[str] = []
        try:
            ids.update(
                docker(
                    "container",
                    "ls",
                    "-a",
                    "--no-trunc",
                    "-q",
                    "--filter",
                    "label=narrare.pg19-proof=" + prefix,
                )
                .decode()
                .splitlines()
            )
        except OSError, subprocess.CalledProcessError:
            failures.append("container discovery")
        for cid in sorted(ids):
            try:
                docker("rm", "-fv", cid)
            except OSError, subprocess.CalledProcessError:
                failures.append("remove " + cid)
        for kind in ("container", "volume", "network"):
            try:
                remaining = docker(
                    kind,
                    "ls",
                    *(["-a"] if kind == "container" else []),
                    "-q",
                    "--filter",
                    "name=" + prefix,
                )
                if remaining:
                    failures.append(kind + " remaining")
                else:
                    print(kind, "absent")
            except OSError, subprocess.CalledProcessError:
                failures.append(kind + " inspection")
        if failures:
            raise RuntimeError(prefix + " cleanup: " + ", ".join(failures))


if __name__ == "__main__":
    prepared_restore_matrix()
