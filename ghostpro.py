"""Local project memory, task ledger and read-only source preflight. No model calls."""
import ast, datetime as dt, json, os, pathlib, re, threading, time, uuid

ROLES = {
    "architecte": ("Architecture", "high", "Définir le choix et ses compromis ; proposer un plan incrémental."),
    "developpeur": ("Développement", "medium", "Modifier uniquement le code nécessaire, tester les régressions."),
    "testeur": ("Tests", "low", "Vérifier les critères, cas limites et régressions ; rapporter les résultats."),
    "reviewer": ("Revue", "medium", "Rechercher bugs, sécurité et régressions ; classer les constats.")
}
SECRET = re.compile(r'(?i)(-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk-(?:proj-)?[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9]{20,}|github_pat_[a-z0-9_]{20,}|AKIA[A-Z0-9]{16})\b|\b(?:api[_ -]?key|password|passwd|secret|access[_ -]?token|client[_ -]?secret)\s*[:=]\s*["\']?[a-z0-9=+/_.!@#$%^&*~-]{8,})')
EXTS = {".py",".cs",".js",".ts",".jsx",".tsx",".java",".go",".rs",".sh",".sql",".css",".html",".json",".yaml",".yml",".csproj",".xml",".md"}
SKIP = {"node_modules","vendor","build","dist","bin","obj","packages","__pycache__","coverage","venv","target","secrets","credentials","auth","private"}
MAX_FILES, MAX_BYTES = 500, 8*1024*1024

def estimate(s): return (len(s.encode("utf-8")) + 3)//4
def now(): return dt.datetime.now(dt.timezone.utc).isoformat()
def clean(value, limit, required=False):
    if not isinstance(value, str): raise ValueError("Texte attendu.")
    value=value.strip()
    if len(value)>limit or (required and not value): raise ValueError("Texte trop long ou vide.")
    if SECRET.search(value): raise ValueError("Secret potentiel détecté. Retire-le avant de sauvegarder.")
    return value
def number(value, bound=10**10):
    if isinstance(value,bool) or not isinstance(value,int) or not 0<=value<=bound: raise ValueError("Nombre invalide.")
    return value
def rootpath(value):
    raw=pathlib.Path(value).expanduser()
    if not raw.is_absolute(): raise ValueError("Chemin absolu de projet requis.")
    p=raw.resolve(strict=True)
    if not p.is_dir() or p==pathlib.Path.home() or p==pathlib.Path(p.anchor) or any(x.startswith(".") for x in p.parts[1:]):
        raise ValueError("Sélectionne un dossier de projet dédié, pas le dossier personnel ou système.")
    home=pathlib.Path.home().resolve()
    if home not in p.parents: raise ValueError("Le dossier projet doit être situé dans ton espace personnel.")
    return p
def scan(path):
    root=rootpath(path); findings=[]; count=0; total=0; partial=False
    def find(code, rel, line=0): 
        if len(findings)<150: findings.append({"check":code,"file":rel,"line":line})
    for folder, dirs, files in os.walk(root,followlinks=False):
        dirs[:]=sorted(d for d in dirs if not d.startswith(".") and d.lower() not in SKIP and not (pathlib.Path(folder)/d).is_symlink())
        for name in sorted(files):
            if count>=MAX_FILES or total>=MAX_BYTES: partial=True; break
            p=pathlib.Path(folder)/name
            if name.startswith(".") or p.suffix.lower() not in EXTS or p.is_symlink() or any(t in name.lower() for t in ("secret","credential","password","auth.json","token","keystore")): continue
            try:
                if not p.is_file() or p.stat().st_size>256*1024: partial=True; continue
                data=p.read_bytes(); total+=len(data);count+=1; s=data.decode("utf-8")
            except (OSError,UnicodeError): partial=True;continue
            rel=p.relative_to(root).as_posix()
            if p.suffix==".py":
                try: ast.parse(s)
                except SyntaxError as e: find("Syntaxe Python",rel,e.lineno or 0)
            if p.suffix==".json":
                try: json.loads(s)
                except json.JSONDecodeError as e: find("JSON invalide",rel,e.lineno)
            for i,l in enumerate(s.splitlines(),1):
                if SECRET.search(l): find("Secret potentiel (valeur masquée)",rel,i)
                if l.startswith(("<<<<<<< ","=======",">>>>>>> ")): find("Marqueur de conflit potentiel",rel,i)
                if l.endswith((" ","\t")): find("Espace final",rel,i)
        if count>=MAX_FILES or total>=MAX_BYTES: break
    return {"files":count,"bytes":total,"findings":findings,"partial":partial or len(findings)>=150,"at":now(),"scope":"Analyse statique locale (Python, JSON, conflits, espaces, heuristique secrets). Aucun test projet exécuté."}

class Studio:
    def __init__(self,state):
        self.file=pathlib.Path(state)/"ghostpro.json";self.lock=threading.RLock()
    def load(self):
        if not self.file.exists(): return {"projects":[]}
        with self.file.open(encoding="utf-8") as f: return json.load(f)
    def save(self,data):
        self.file.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        temp=self.file.with_suffix(".tmp")
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,"w",encoding="utf-8") as f: json.dump(data,f,ensure_ascii=False)
        os.chmod(temp,0o600);os.replace(temp,self.file)
    def action(self,payload):
        with self.lock:
            d=self.load(); action=payload.get("action")
            if action=="list":return d
            if action=="create":
                name=clean(payload.get("name"),80,True);path=str(rootpath(clean(payload.get("path"),1000,True)))
                if len(d["projects"])>=50:raise ValueError("50 projets maximum.")
                if any(x["path"]==path for x in d["projects"]):raise ValueError("Projet déjà enregistré.")
                pr={"id":uuid.uuid4().hex,"name":name,"path":path,"memory":"","tasks":[],"review":None}
                d["projects"].append(pr);self.save(d);return d
            p=next((x for x in d["projects"] if x["id"]==payload.get("project")),None)
            if p is None: raise ValueError("Projet introuvable.")
            if action=="delete":
                d["projects"].remove(p);self.save(d);return d
            if action=="memory":
                raw=clean(payload.get("memory"),10000)
                # Deduplicate normalized lines; preserve original case and order.
                lines=[];seen=set()
                for line in raw.splitlines():
                    key=line.rstrip()
                    if key.strip() and key not in seen:seen.add(key);lines.append(key)
                p["memory"]="\n".join(lines);self.save(d);return {"data":d,"estimate":estimate(p["memory"]),"savedEstimate":max(0,estimate(raw)-estimate(p["memory"]))}
            if action=="task_create":
                if len(p["tasks"])>=200:raise ValueError("200 tâches maximum par projet.")
                role=payload.get("role")
                if role not in ROLES:raise ValueError("Rôle inconnu.")
                title=clean(payload.get("title"),150,True); goal=clean(payload.get("goal"),4000,True)
                budget=number(payload.get("budget")); baseline=number(payload.get("baseline",0)); complexity=payload.get("complexity","normal")
                if complexity not in ("simple","normal","complexe"):raise ValueError("Complexité invalide.")
                p["tasks"].append({"id":uuid.uuid4().hex,"title":title,"goal":goal,"role":role,"budget":budget,"baseline":baseline,"complexity":complexity,"state":"planned","created":now(),"started":None,"ended":None,"result":"","used":None,"usageSource":None})
            elif action=="review":
                p["review"]=scan(p["path"])
            else:
                t=next((x for x in p["tasks"] if x["id"]==payload.get("task")),None)
                if t is None: raise ValueError("Tâche introuvable.")
                if action=="task_prompt":
                    label, effort, instruction=ROLES[t["role"]]
                    effort={"simple":"low","complexe":"high"}.get(t["complexity"],effort)
                    prompt=f"Rôle : {label}\nObjectif : {t['goal']}\n{instruction}\nProjet : {p['name']}\nMémoire utile :\n{p['memory'] or 'Non renseignée.'}\nBudget indicatif : {t['budget']} tokens. Contexte ciblé, appels minimaux. Ne lis pas de secrets. Vérifie et résume."
                    return {"prompt":prompt,"estimate":estimate(prompt),"effort":effort,"budget":t["budget"],"baseline":t["baseline"],"savingsEstimate":max(0,t["baseline"]-estimate(prompt)) if t["baseline"] else None}
                if action=="task_start":
                    if t["state"]!="planned":raise ValueError("Tâche déjà démarrée.")
                    t.update(state="running",started=now())
                elif action=="task_finish":
                    if t["state"]!="running":raise ValueError("Démarre la tâche avant de la terminer.")
                    used=payload.get("used")
                    source=payload.get("usageSource")
                    if used is not None:
                        used=number(used)
                        if source not in ("observed","estimate","reported"):raise ValueError("Source de mesure requise.")
                    observed_id=payload.get("observedId") if source=="observed" and used is not None else None
                    if observed_id is not None:
                        if not isinstance(observed_id,str) or not re.fullmatch(r"[0-9a-f]{8}",observed_id):raise ValueError("Référence de mesure invalide.")
                        if any(other.get("observedId")==observed_id for pr in d["projects"] for other in pr["tasks"]):raise ValueError("Cette mesure est déjà associée à une tâche.")
                    duration=payload.get("observedDurationMs") if observed_id else None
                    if duration is not None: duration=number(duration)
                    model=clean(payload.get("observedModel",""),150) if observed_id else ""
                    t.update(state="done",ended=now(),result=clean(payload.get("result",""),2000),used=used,usageSource=source if used is not None else None,observedId=observed_id,observedDurationMs=duration,observedModel=model)
                elif action=="task_delete":p["tasks"].remove(t)
                else:raise ValueError("Action inconnue.")
            self.save(d);return d
