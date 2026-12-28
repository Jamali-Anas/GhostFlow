#!/usr/bin/env python3
"""Local, read-only Codex analytics plus user-initiated official sign-in."""
import argparse, datetime as dt, json, os, sys, pathlib, queue, secrets, shutil, sqlite3, subprocess, threading, time, urllib.parse, webbrowser, shlex, collections, hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from radar import record_and_predict
from ghostpro import Studio
ROOT=pathlib.Path(__file__).resolve().parent
PORT=8765
CSRF=secrets.token_urlsafe(32)
MAX_BODY=4096
def platform_state_dir():
    if os.name=="nt":return pathlib.Path(os.environ.get("LOCALAPPDATA",pathlib.Path.home()/"AppData/Local"))/"GhostFlow"
    if sys.platform=="darwin":return pathlib.Path.home()/"Library/Application Support/GhostFlow"
    return pathlib.Path.home()/".local/share/codex-usage-studio"
STATE_DIR=pathlib.Path(os.environ.get("STUDIO_STATE_DIR",platform_state_dir()))
GHOSTPRO=Studio(STATE_DIR)
def codex_executable():
    found=shutil.which("codex.exe") if os.name=="nt" else None
    found=found or shutil.which("codex")
    if found:return found
    home=pathlib.Path.home()
    paths=[home/".local/bin/codex",pathlib.Path("/opt/homebrew/bin/codex"),pathlib.Path("/usr/local/bin/codex")]
    if os.name=="nt":paths=[pathlib.Path(os.environ.get("APPDATA",home/"AppData/Roaming"))/"npm/codex.cmd",home/".local/bin/codex.exe"]
    for path in paths:
        if path.is_file():return str(path)
    raise FileNotFoundError("Installe le Codex CLI officiel sur cet ordinateur.")
def launch_command(home):
    if os.name=="nt":return "$env:CODEX_HOME = '"+str(home).replace("'","''")+"'; codex"
    return "CODEX_HOME="+shlex.quote(str(home))+" codex"
DEFAULT_HOME=pathlib.Path(os.environ.get("CODEX_HOME",pathlib.Path.home()/".codex")).expanduser().resolve()

class Profiles:
    def __init__(self,root):
        self.root=root;self.file=root/"profiles.json";self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        os.chmod(root,0o700)
        self.items=[{"id":"default","label":"Principal","email":None,"plan":None}];self.active="default"
        try:
            data=json.loads(self.file.read_text())
            for v in data.get("profiles",[]):
                if v.get("id")=="default":
                    self.items[0].update({k:v.get(k) for k in ("email","plan")})
                elif isinstance(v.get("id"),str) and len(v["id"])==24 and all(c in "0123456789abcdef" for c in v["id"]) and (self.root/"profiles"/v["id"]).is_dir():
                    self.items.append({"id":v["id"],"label":str(v.get("label","Profil"))[:40],"email":v.get("email"),"plan":v.get("plan")})
            if any(v["id"]==data.get("active") for v in self.items):self.active=data["active"]
        except (OSError,ValueError,TypeError,AttributeError):pass
    def save(self):
        temp=self.root/("profiles-"+secrets.token_hex(8)+".tmp")
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w") as f:json.dump({"profiles":self.items,"active":self.active},f,ensure_ascii=False)
        os.replace(temp,self.file)
    def home(self,key=None):
        key=key or self.active
        return DEFAULT_HOME if key=="default" else (self.root/"profiles"/key).resolve()
    def create(self,label):
        label=str(label).strip()
        if not 1<=len(label)<=40 or any(ord(c)<32 for c in label):raise RpcError("Nom de profil invalide (1–40 caractères).")
        if len(self.items)>=20:raise RpcError("Maximum de 20 profils locaux.")
        if any(v["label"].casefold()==label.casefold() for v in self.items):raise RpcError("Ce nom existe déjà.")
        key=secrets.token_hex(12);home=self.root/"profiles"/key
        home.mkdir(mode=0o700,parents=True)
        os.chmod(home,0o700);os.chmod(home.parent,0o700)
        # Codex itself manages authentication; prefer OS keyring, its official auto fallback.
        fd=os.open(home/"config.toml",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w") as f:f.write('cli_auth_credentials_store = "auto"\n')
        self.items.append({"id":key,"label":label,"email":None,"plan":None})
        self.active=key;self.save();return key
    def select(self,key):
        if not any(v["id"]==key for v in self.items):raise RpcError("Profil inconnu.")
        self.active=key;self.save()
    def observed(self,account):
        if not account:return
        v=next(x for x in self.items if x["id"]==self.active)
        if v.get("email")!=account.get("email") or v.get("plan")!=account.get("planType"):
            v["email"]=account.get("email");v["plan"]=account.get("planType");self.save()
    def public(self):
        return {"active":self.active,"profiles":self.items,"cliCommand":launch_command(self.home()),"shell":"powershell" if os.name=="nt" else "posix"}

PROFILES=Profiles(STATE_DIR)


class RpcError(Exception): pass
class CodexRPC:
    def __init__(self,home=None):
        self.home=home or DEFAULT_HOME
        self.proc=None; self.pending={}; self.n=0; self.lock=threading.RLock()
    def start(self):
        if self.proc and self.proc.poll() is None:return
        executable=codex_executable()
        env=os.environ.copy();env["CODEX_HOME"]=str(self.home)
        if self.home!=DEFAULT_HOME:
            for key in ("OPENAI_API_KEY","CODEX_ACCESS_TOKEN","CHATGPT_ACCESS_TOKEN"):env.pop(key,None)
        self.proc=subprocess.Popen([executable,"app-server","--listen","stdio://"],env=env,creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1)
        proc=self.proc
        def reader():
            try:
                for line in proc.stdout:
                    try: d=json.loads(line)
                    except (ValueError,TypeError):continue
                    if "id" in d and ("result" in d or "error" in d):
                        with self.lock:
                            q=self.pending.pop(d["id"],None)
                        if q:q.put(d)
            finally:
                with self.lock:
                    for q in self.pending.values():q.put({"error":{"message":"Serveur Codex arrêté."}})
                    self.pending.clear()
        threading.Thread(target=reader,daemon=True).start()
        self._call("initialize",{"clientInfo":{"name":"codex_usage_studio","title":"Codex Usage Studio","version":"1.0.0"},"capabilities":{"experimentalApi":True}})
        self._send({"method":"initialized"})
    def _send(self,d):
        with self.lock:
            self.proc.stdin.write(json.dumps(d,separators=(",",":"))+"\n")
            self.proc.stdin.flush()
    def _call(self,method,params):
        with self.lock:
            self.n+=1;n=self.n;q=queue.Queue(maxsize=1);self.pending[n]=q
        try:
            self._send({"id":n,"method":method,"params":params})
            try:d=q.get(timeout=22)
            except queue.Empty:raise RpcError("Le serveur Codex tarde à répondre.")
            if "error" in d:raise RpcError("Cette fonction n’est pas disponible dans le serveur Codex.")
            return d.get("result") or {}
        finally:
            with self.lock:self.pending.pop(n,None)
    def call(self,m,p):
        self.start()
        return self._call(m,p)
    def close(self):
        if self.proc and self.proc.poll() is None:self.proc.terminate()

RPC=CodexRPC(PROFILES.home())
CACHE_LOCK=threading.RLock()
CACHE=None; CACHE_AT=0
SWITCH_MAP={}
def local_metrics(account_id,home=None):
    # Aggregate only metadata, never titles, transcripts, credentials or prompt contents.
    home=home or DEFAULT_HOME
    candidates=sorted(home.glob("state_*.sqlite"),key=lambda p:p.stat().st_mtime,reverse=True)
    if not candidates:return {"available":False}
    try:
        db=sqlite3.connect(candidates[0].resolve().as_uri()+"?mode=ro",uri=True,timeout=2)
        try:
            cols={x[1] for x in db.execute("pragma table_info(threads)")}
            if not {"model","tokens_used"}.issubset(cols):return {"available":False}
            where="";params=()
            if account_id and "creator_account_id" in cols:
                where=" WHERE creator_account_id=?";params=(account_id,)
            rows=db.execute("SELECT COALESCE(model,'Non renseigné'),COUNT(*),COALESCE(SUM(tokens_used),0) FROM threads"+where+" GROUP BY model ORDER BY 3 DESC LIMIT 12",params).fetchall()
            return {"available":True,"scope":"Compte actif" if where else "Tous comptes locaux (non attribués)","rows":[{"model":str(x[0])[:70],"threads":int(x[1]),"tokens":max(0,int(x[2]))} for x in rows]}
        finally:db.close()
    except (OSError,sqlite3.Error,ValueError):return {"available":False}

def hourly_metrics(account_id,home=None):
    # Account-scoped local token events only. Never send transcripts, full paths, prompts, titles or raw IDs. Project basename and opaque digest only.
    home=home or DEFAULT_HOME
    result={"available":False,"scope":"Événements locaux de ce profil","timezone":dt.datetime.now().astimezone().tzname(),"points":[],"models":[],"sessions":[],"projects":[],"tasks":[],"sessionCount":0,"projectCount":0,"events":0,"partial":False,"days":7}
    if not account_id:return result
    now=dt.datetime.now(dt.timezone.utc);cutoff=now-dt.timedelta(days=7)
    values=collections.defaultdict(lambda:{"tokens":0,"input":0,"cached":0,"output":0,"reasoning":0,"events":0})
    models=collections.defaultdict(int);session_rows=[];projects={};tasks=[];cap=80*1024*1024;size=0
    files=[]
    try:
        for path in (home/"sessions").rglob("*.jsonl"):
            st=path.stat()
            if st.st_mtime>=cutoff.timestamp():files.append((st.st_mtime,st.st_size,path))
        for _,length,path in sorted(files,reverse=True):
            if size+length>cap:
                result["partial"]=True;continue
            size+=length;account_match=False;model="Non renseigné";prev=None;project="Non renseigné";project_key="unknown"
            session_key=hashlib.sha256(str(path).encode()).hexdigest()[:8];first=None;end=None;session_models=collections.Counter();active_task=None;sv={"tokens":0,"input":0,"cached":0,"output":0,"reasoning":0,"events":0,"maxInput":0,"contextPct":None}
            try:
                with path.open(errors="replace") as file:
                    for line in file:
                        if not any(k in line for k in ('"session_meta"','"turn_context"','"token_count"','"task_started"','"task_complete"')):continue
                        try:d=json.loads(line)
                        except ValueError:continue
                        payload=d.get("payload") or {}
                        if not isinstance(payload,dict):continue
                        typ=d.get("type")
                        if typ=="session_meta":
                            account_match=payload.get("creator_account_id")==account_id
                            if account_match:
                                cwd=str(payload.get("cwd") or "");project=pathlib.Path(cwd).name or "Non renseigné";project_key=hashlib.sha256(cwd.encode()).hexdigest()[:10] if cwd else "unknown"
                            continue
                        if typ=="turn_context":
                            if account_match:model=str(payload.get("model") or "Non renseigné")[:70]
                            continue
                        if account_match and payload.get("type")=="task_started":
                            turn=payload.get("turn_id") or payload.get("root_turn_id")
                            active_task={"turn":turn,"usage":{"tokens":0,"input":0,"cached":0,"output":0,"reasoning":0},"events":0,"models":collections.Counter()};continue
                        if account_match and payload.get("type")=="task_complete":
                            turn=payload.get("turn_id") or payload.get("root_turn_id")
                            if active_task and active_task["turn"]==turn and active_task["events"]:
                                try:stamp=dt.datetime.fromisoformat(str(d.get("timestamp")).replace("Z","+00:00"))
                                except ValueError:stamp=None
                                if stamp and stamp.tzinfo is None:stamp=stamp.replace(tzinfo=dt.timezone.utc)
                                if stamp and stamp>=cutoff:
                                    key=hashlib.sha256((session_key+str(turn)).encode()).hexdigest()[:8]
                                    dur=payload.get("duration_ms");ttft=payload.get("time_to_first_token_ms")
                                    tasks.append({"id":key,"project":project[:80],"model":active_task["models"].most_common(1)[0][0],"models":[k for k,_ in active_task["models"].most_common()],"completed":stamp.astimezone().isoformat(),"durationMs":dur if isinstance(dur,int) and dur>=0 else None,"firstTokenMs":ttft if isinstance(ttft,int) and ttft>=0 else None,"events":active_task["events"],**active_task["usage"]})
                            active_task=None;continue
                        if not account_match or payload.get("type")!="token_count":continue
                        info=payload.get("info") or {};total=info.get("total_token_usage") or {};last=info.get("last_token_usage") or {}
                        if not isinstance(total.get("total_tokens"),int):continue
                        fields={"tokens":"total_tokens","input":"input_tokens","cached":"cached_input_tokens","output":"output_tokens","reasoning":"reasoning_output_tokens"}
                        # A repeated snapshot adds nothing; monotonic delta avoids double-counting.
                        # First/reset snapshots only use last usage, never historical cumulative totals.
                        usage={}
                        for k,field in fields.items():
                            t=total.get(field);prev_t=(prev or {}).get(field)
                            if isinstance(t,int) and isinstance(prev_t,int) and t>=prev_t:usage[k]=t-prev_t
                            elif isinstance(last.get(field),int):usage[k]=max(0,last[field])
                            else:usage[k]=0
                        prev=total
                        if usage["tokens"]<=0:continue
                        try:stamp=dt.datetime.fromisoformat(str(d.get("timestamp")).replace("Z","+00:00"))
                        except ValueError:continue
                        if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=dt.timezone.utc)
                        if stamp<cutoff:continue
                        hour=stamp.astimezone().replace(minute=0,second=0,microsecond=0)
                        key=hour.isoformat()
                        v=values[key]
                        for k,u in usage.items():v[k]+=u
                        v["events"]+=1;models[model]+=usage["tokens"]
                        if active_task:
                            for k,u in usage.items():active_task["usage"][k]+=u
                            active_task["events"]+=1;active_task["models"][model]+=usage["tokens"]
                        for k,u in usage.items():sv[k]+=u
                        sv["events"]+=1;session_models[model]+=usage["tokens"]
                        first=min(first,stamp) if first else stamp;end=max(end,stamp) if end else stamp
                        last_input=last.get("input_tokens")
                        if isinstance(last_input,int) and last_input>=0:
                            sv["maxInput"]=max(sv["maxInput"],last_input)
                            window=info.get("model_context_window")
                            if isinstance(window,int) and window>0:
                                pct=round(last_input/window*100,1)
                                sv["contextPct"]=max(sv["contextPct"] or 0,pct)
            except OSError:result["partial"]=True
            if sv["events"] and first and end:
                label=project[:80]
                row={"id":session_key,"project":label,"projectKey":project_key,"first":first.astimezone().isoformat(),"last":end.astimezone().isoformat(),"spanSeconds":int((end-first).total_seconds()),"models":[{"model":k,"tokens":v} for k,v in session_models.most_common()],**sv}
                session_rows.append(row)
                g=projects.setdefault(project_key,{"id":project_key,"name":label,"sessions":0,"tokens":0,"input":0,"cached":0,"output":0,"reasoning":0,"events":0,"maxInput":0,"contextPct":None,"models":collections.Counter(),"spanSeconds":0})
                for k in ("tokens","input","cached","output","reasoning","events"):g[k]+=sv[k]
                g["sessions"]+=1;g["maxInput"]=max(g["maxInput"],sv["maxInput"]);g["spanSeconds"]+=row["spanSeconds"];g["models"].update(session_models)
                if sv["contextPct"] is not None:g["contextPct"]=max(g["contextPct"] or 0,sv["contextPct"])
        for g in projects.values():g["models"]=[{"model":k,"tokens":v} for k,v in g["models"].most_common()]
        result["sessionCount"]=len(session_rows);result["projectCount"]=len(projects);result["tasks"]=sorted(tasks,key=lambda x:x["completed"],reverse=True)[:60]
        result["sessions"]=sorted(session_rows,key=lambda x:x["tokens"],reverse=True)[:60]
        result["projects"]=sorted(projects.values(),key=lambda x:x["tokens"],reverse=True)[:40]
        result["points"]=[{"hour":k,**v} for k,v in sorted(values.items())]
        result["events"]=sum(v["events"] for v in values.values())
        result["models"]=[{"model":k,"tokens":v} for k,v in sorted(models.items(),key=lambda x:x[1],reverse=True)]
        result["available"]=bool(result["points"])
        return result
    except OSError:return result

def safe_window(w):
    if not isinstance(w,dict):return None
    return {k:w.get(k) for k in ("usedPercent","resetsAt","windowDurationMins")}
def safe_rate(r):
    return {"name":r.get("limitName") or r.get("limitId") or "Codex","primary":safe_window(r.get("primary")),"secondary":safe_window(r.get("secondary")),"credits":{k:(r.get("credits") or {}).get(k) for k in ("hasCredits","unlimited","balance")},"blocked":r.get("rateLimitReachedType"),"spendControlReached":r.get("spendControlReached")}
def dashboard(force=False):
    global CACHE,CACHE_AT,SWITCH_MAP
    with CACHE_LOCK:
        if CACHE is not None and not force and time.monotonic()-CACHE_AT<60:return CACHE
        errors=[]
        def call(m,p):
            try:return RPC.call(m,p)
            except (RpcError,OSError,ValueError):errors.append(m);return {}
        ar=call("account/read",{"refreshToken":False})
        ac=ar.get("account") or {}; connected=bool(ac)
        try:PROFILES.observed(ac)
        except OSError:pass
        sessions=call("accountSession/list",{"refreshWorkspaceMetadata":False})
        u=call("account/usage/read",{}) if connected else {}
        rates=call("account/rateLimits/read",{}) if connected else {}
        catalog=call("model/list",{"includeHidden":False,"limit":100}) if connected else {}
        data={"platform":"Windows" if os.name=="nt" else "macOS" if sys.platform=="darwin" else "Linux","connected":connected,"account":{"email":ac.get("email"),"plan":ac.get("planType"),"workspace":ac.get("workspaceName"),"type":ac.get("type")},"errors":errors,"updatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),"usageAvailable":bool(u.get("summary")) or u.get("dailyUsageBuckets") is not None,"summary":{k:(u.get("summary") or {}).get(k) for k in ("lifetimeTokens","peakDailyTokens","longestRunningTurnSec","longestStreakDays","currentStreakDays")},"daily":[{"date":x.get("startDate"),"tokens":x.get("tokens")} for x in (u.get("dailyUsageBuckets") or []) if isinstance(x.get("tokens"),int) and isinstance(x.get("startDate"),str)],"limits":[safe_rate(v) for v in (rates.get("rateLimitsByLimitId") or {}).values() if isinstance(v,dict)] or ([safe_rate(rates["rateLimits"])] if rates.get("rateLimits") else []),"ordinaryUsageAllowed":rates.get("ordinaryUsageAllowed"),"sessions":[],"supportsSwitching":bool(sessions.get("supportsChatgptAccountSwitching"))}
        SWITCH_MAP={}
        for s in sessions.get("sessions",[]):
            ws=[]
            for w in s.get("workspaces",[]):
                if w.get("isDeactivated") or w.get("canAccessWithSession") is False:continue
                key=secrets.token_urlsafe(14);SWITCH_MAP[key]=(s.get("sessionId"),w.get("accountId"))
                ws.append({"key":key,"name":w.get("name") or ("Personnel" if w.get("kind")=="personal" else "Espace"),"selected":s.get("isActive") and w.get("accountId")==s.get("selectedWorkspaceAccountId")})
            data["sessions"].append({"email":s.get("email"),"name":s.get("displayName"),"active":bool(s.get("isActive")),"workspaces":ws})
        account_id=(ar.get("workspaceRouting") or {}).get("chatgptAccountId")
        data["device"]=local_metrics(account_id,PROFILES.home())
        data["hourly"]=hourly_metrics(account_id,PROFILES.home())
        data["profiles"]=PROFILES.public()
        try:data["radar"]=record_and_predict(STATE_DIR,PROFILES.active,account_id,rates)
        except (OSError,sqlite3.Error,ValueError):data["radar"]={"available":False,"windows":[],"reason":"Historique quota indisponible."}
        data["models"]=[{"name":m.get("displayName") or m.get("model"),"model":m.get("model") or m.get("id"),"default":bool(m.get("isDefault")),"defaultEffort":m.get("defaultReasoningEffort"),"efforts":[e.get("reasoningEffort") for e in m.get("supportedReasoningEfforts",[]) if e.get("reasoningEffort")]} for m in catalog.get("data",[]) if not m.get("hidden") and (m.get("model") or m.get("id"))]
        CACHE=data;CACHE_AT=time.monotonic()
        return data

def action(kind,payload):
    global CACHE,CACHE_AT,RPC
    with CACHE_LOCK:
        if kind in {"profile_create","profile_select"}:
            if kind=="profile_create":PROFILES.create(payload.get("label",""))
            else:PROFILES.select(payload.get("key"))
            RPC.close();RPC=CodexRPC(PROFILES.home());CACHE=None;CACHE_AT=0
            return {"note":"Profil sélectionné. Le compte principal n’a pas été modifié."}
        if kind=="signin":
            # User explicitly invokes official browser OAuth; no password or token handling here.
            if CACHE and CACHE.get("supportsSwitching"):
                result=RPC.call("accountSession/add",{"switchToAddedAccount":True})
            else:
                result=RPC.call("account/login/start",{"type":"chatgpt"})
        elif kind=="switch":
            if not CACHE:raise RpcError("Actualise d’abord le tableau de bord.")
            pair=SWITCH_MAP.get(payload.get("key"))
            if not pair or not all(pair):raise RpcError("Compte expiré ou non accessible. Actualise.")
            if not CACHE.get("supportsSwitching"):raise RpcError("Changement multi-compte non pris en charge par cette version.")
            result=RPC.call("accountSession/switch",{"sessionId":pair[0],"accountId":pair[1],"allowBrowserLogin":True})
        else:raise RpcError("Action inconnue.")
        CACHE=None;CACHE_AT=0
        url=result.get("authUrl") or result.get("auth_url")
        if url:
            parts=urllib.parse.urlsplit(url)
            if parts.scheme!="https" or parts.hostname not in {"auth.openai.com","auth0.openai.com","chatgpt.com","www.chatgpt.com","accounts.openai.com"}:raise RpcError("Adresse de connexion inattendue ; utilise l’application Codex officielle.")
            return {"url":url,"note":"Termine la connexion dans le navigateur officiel, puis actualise le tableau de bord."}
        return {"note":"Demande traitée. Actualise pour vérifier le compte actif."}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def good_host(self):
        return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}"}
    def send_bytes(self,data,ctype,status=200):
        self.send_response(status)
        self.send_header("Content-Type",ctype);self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer");self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers();self.wfile.write(data)
    def json(self,obj,status=200):self.send_bytes(json.dumps(obj,ensure_ascii=False).encode(),"application/json; charset=utf-8",status)
    def do_GET(self):
        if not self.good_host():return self.json({"error":"Host refusé."},403)
        path=urllib.parse.urlsplit(self.path).path
        if path=="/api/dashboard":
            try:
                force=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("refresh")==["1"]
                return self.json(dashboard(force))
            except Exception:return self.json({"error":"Impossible de lire Codex. Vérifie la connexion officielle."},503)
        if path=="/api/session":return self.json({"csrf":CSRF})
        if path=="/health":return self.json({"app":"Codex Usage Studio"})
        assets={"/":"index.html","/style.css":"style.css","/app.js":"app.js","/ghostpro.js":"ghostpro.js","/icon.svg":"icon.svg"}
        if path not in assets:return self.json({"error":"Absent."},404)
        file=ROOT/"web"/assets[path];ct={".html":"text/html; charset=utf-8",".css":"text/css; charset=utf-8",".js":"text/javascript; charset=utf-8",".svg":"image/svg+xml"}[file.suffix]
        return self.send_bytes(file.read_bytes(),ct)
    def do_POST(self):
        origins={f"http://127.0.0.1:{self.server.server_port}",f"http://localhost:{self.server.server_port}"}
        if not self.good_host() or self.headers.get("Origin") not in origins or not secrets.compare_digest(self.headers.get("X-CSRF-Token",""),CSRF):return self.json({"error":"Requête refusée."},403)
        if self.path not in {"/api/signin","/api/switch","/api/profile_create","/api/profile_select","/api/ghostpro"}:return self.json({"error":"Absent."},404)
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=(65536 if self.path=="/api/ghostpro" else MAX_BODY):raise ValueError()
            payload=json.loads(self.rfile.read(length))
            if not isinstance(payload,dict):raise ValueError()
            if self.path=="/api/ghostpro":
                try:return self.json(GHOSTPRO.action(payload))
                except ValueError as e:return self.json({"error":str(e)},400)
            return self.json(action(self.path.split("/")[-1],payload))
        except (RpcError,OSError,ValueError) as e:return self.json({"error":str(e) if isinstance(e,RpcError) else "Action indisponible."},400)

def main():
    p=argparse.ArgumentParser();p.add_argument("--port",type=int,default=PORT);p.add_argument("--open",action="store_true");a=p.parse_args()
    try:server=ThreadingHTTPServer(("127.0.0.1",a.port),Handler)
    except OSError:
        if a.open:
            import urllib.request
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{a.port}/health",timeout=2) as res:
                    if json.load(res).get("app")=="Codex Usage Studio":webbrowser.open(f"http://127.0.0.1:{a.port}/");return
            except Exception:pass
        raise
    if a.open:threading.Timer(.3,lambda:webbrowser.open(f"http://127.0.0.1:{a.port}/")).start()
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:RPC.close();server.server_close()
if __name__=="__main__":main()
