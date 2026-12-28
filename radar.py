"""Quota telemetry from already-fetched official snapshots, no additional requests."""
import hashlib, os, sqlite3, time

def predict(points, reset, duration, now):
    """Estimate from a stable-reset segment. Never infer recovery or authorize usage."""
    pts=sorted((int(t),float(p)) for t,p in points if 0<=p<=100)
    if pts:
        # Counter decrease signifies a new segment, even with unchanged reset timestamp.
        start=0
        for idx in range(1,len(pts)):
            if pts[idx][1]<pts[idx-1][1]:start=idx
        pts=pts[start:]
    lookback=7200 if duration<=360 else 86400
    pts=[(t,p) for t,p in pts if t>=now-lookback]
    result={"points":[{"at":t,"pct":p} for t,p in pts[-120:]],"count":len(pts),"status":"collecting","rate":None,"eta100":None,"beforeReset":None,"confidence":None,"spanMins":0}
    if len(pts)<3:return result
    span=(pts[-1][0]-pts[0][0])/60
    result["spanMins"]=round(span,1)
    if span<10:return result
    if not reset or reset<=now or now-pts[-1][0]>360:
        result["status"]="stale";return result
    delta=pts[-1][1]-pts[0][1]
    if delta<1:result["status"]="stable";return result
    rate=delta/(span/60)
    if rate<=0:return result
    eta=round(pts[-1][0]+(100-pts[-1][1])/rate*3600)
    result.update({"status":"projected","rate":round(rate,2),"eta100":eta,"beforeReset":eta<reset,"confidence":"indicative" if len(pts)>=6 and span>=30 else "faible"})
    return result

def record_and_predict(root,profile,account_id,rates,now=None):
    if not account_id or not rates:return {"available":False,"windows":[]}
    rate_id=rates.get("accountId")
    if rate_id and rate_id!=account_id:return {"available":False,"windows":[],"reason":"Compte du relevé différent."}
    now=int(now or time.time());slot=now//120*120
    digest=hashlib.sha256((profile+"|"+str(account_id)).encode()).hexdigest()
    dbfile=root/"quota-radar.sqlite"
    fd=os.open(dbfile,os.O_CREAT|os.O_RDWR,0o600);os.close(fd);os.chmod(dbfile,0o600)
    db=sqlite3.connect(dbfile,timeout=3)
    try:
        db.execute("CREATE TABLE IF NOT EXISTS samples(scope TEXT,bucket TEXT,kind TEXT,reset INTEGER,duration INTEGER,slot INTEGER,ts INTEGER,pct INTEGER,PRIMARY KEY(scope,bucket,kind,reset,slot))")
        db.execute("DELETE FROM samples WHERE ts<?",(now-30*86400,))
        buckets=rates.get("rateLimitsByLimitId") or ({"codex":rates["rateLimits"]} if rates.get("rateLimits") else {})
        windows=[]
        for bid,rate in buckets.items():
            for kind in ("primary","secondary"):
                w=rate.get(kind) or {};pct=w.get("usedPercent");reset=w.get("resetsAt");duration=w.get("windowDurationMins")
                if not isinstance(pct,(float,int)) or not 0<=pct<=100 or not isinstance(duration,int) or duration<=0:continue
                reset=reset if isinstance(reset,int) else 0
                db.execute("INSERT OR REPLACE INTO samples VALUES(?,?,?,?,?,?,?,?)",(digest,str(bid),kind,reset,duration,slot,now,pct))
                points=db.execute("SELECT ts,pct FROM samples WHERE scope=? AND bucket=? AND kind=? AND reset=? AND duration=? AND ts>? ORDER BY ts",(digest,str(bid),kind,reset,duration,now-(7200 if duration<=360 else 86400))).fetchall()
                f=predict(points,reset,duration,now);windows.append({"id":str(bid)+":"+kind,"name":rate.get("limitName") or str(bid),"kind":kind,"durationMins":duration,"reset":reset or None,"pct":pct,"observedAt":now,**f})
        db.commit()
        return {"available":bool(windows),"scopeKey":digest[:12],"windows":windows,"sampleIntervalSeconds":120}
    except sqlite3.Error:return {"available":False,"windows":[],"reason":"Historique local indisponible."}
    finally:db.close()
