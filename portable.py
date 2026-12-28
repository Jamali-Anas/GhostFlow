#!/usr/bin/env python3
"""GhostFlow native cross-platform shell: WebView2 Windows, Cocoa WKWebView macOS."""
import json,os,pathlib,sys,threading,urllib.request
from http.server import ThreadingHTTPServer

def self_test():
    import tempfile,sqlite3
    with tempfile.TemporaryDirectory(prefix="ghostflow-test-") as tmp:
        os.environ["STUDIO_STATE_DIR"]=tmp
        import app,radar
        from pathlib import Path
        assert app.PROFILES.active=="default"
        profile=app.PROFILES.create("Isolated test")
        assert app.Profiles(Path(tmp)).active==profile
        assert app.PROFILES.home()!=app.DEFAULT_HOME
        app.PROFILES.select("default")
        now=1000000
        assert radar.predict([(now-1200,20),(now-600,30),(now,40)],now+3600,300,now)["status"]=="projected"
        srv=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
        t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
        try:
            base=f"http://127.0.0.1:{srv.server_port}"
            with urllib.request.urlopen(base+"/health",timeout=4) as response:assert json.load(response)["app"]=="Codex Usage Studio"
            with urllib.request.urlopen(base+"/",timeout=4) as response:
                html=response.read().decode()
                assert all(x in html for x in ("GhostFlow","promptStudio","taskReport","radar","detective","hourly","quickProfile","forecast","ghostPro","gpScan"))
                assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
            with urllib.request.urlopen(base+"/app.js",timeout=4) as r:assert b"PromptStudio" in r.read()
            with urllib.request.urlopen(base+"/ghostpro.js",timeout=4) as r:assert b"task_prompt" in r.read()
            with urllib.request.urlopen(base+"/api/session",timeout=4) as r: csrf=json.load(r)["csrf"]
            def pro(action,**kwargs):
                req=urllib.request.Request(base+"/api/ghostpro",method="POST",data=json.dumps({"action":action,**kwargs}).encode(),headers={"Origin":base,"X-CSRF-Token":csrf,"Content-Type":"application/json"})
                with urllib.request.urlopen(req,timeout=4) as r:return json.load(r)
            with tempfile.TemporaryDirectory(prefix="ghostflow-pro-test-",dir=Path.home()) as project:
                Path(project,"sample.py").write_text("def broken(:\n",encoding="utf-8")
                Path(project,"sample.json").write_text("{",encoding="utf-8")
                a=pro("create",name="Synthetic",path=project)["projects"][0]
                pid=a["id"]
                assert pro("list")["projects"][0]["id"]==pid
                m=pro("memory",project=pid,memory="Python\nPython\nTests")
                assert m["data"]["projects"][0]["memory"]=="Python\nTests"
                assert m["savedEstimate"]>0
                a=pro("task_create",project=pid,title="Review",goal="Find syntax errors",role="reviewer",budget=1000,baseline=200,complexity="simple")["projects"][0]
                tid=a["tasks"][0]["id"]
                q=pro("task_prompt",project=pid,task=tid); assert q["effort"]=="low" and q["estimate"]>0 and q["savingsEstimate"] is not None
                pro("task_start",project=pid,task=tid)
                t=pro("task_finish",project=pid,task=tid,used=20,usageSource="estimate",result="Synthetic result")["projects"][0]["tasks"][0]
                assert t["state"]=="done" and t["used"]==20
                review=pro("review",project=pid)["projects"][0]["review"]
                assert review["files"]==2 and any(x["check"]=="Syntaxe Python" for x in review["findings"])
                assert any(x["check"]=="JSON invalide" for x in review["findings"])
                try:pro("memory",project=pid,memory="password=syntheticSecret123456")
                except urllib.error.HTTPError as e:assert e.code==400
                else:raise AssertionError("Secret filter failed")
                assert pro("delete",project=pid)["projects"]==[]
            try:
                urllib.request.urlopen(urllib.request.Request(base+"/api/profile_create",method="POST",data=b'{"label":"forbidden"}'),timeout=4)
                raise AssertionError("CSRF protection failed")
            except urllib.error.HTTPError as e:assert e.code==403
        finally:srv.shutdown();srv.server_close()
    print("GhostFlow self-test OK: profiles, forecast, assets, local HTTP, security; no account or AI request.")
    return 0

def main():
    if "--self-test" in sys.argv:return self_test()
    import app
    import webview
    # Only loopback, reuse existing valid local GhostFlow instance when present.
    def healthy(port):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health",timeout=1) as r:return json.load(r).get("app")=="Codex Usage Studio"
        except Exception:return False
    server=None;port=app.PORT
    if not healthy(port):
        try:server=ThreadingHTTPServer(("127.0.0.1",port),app.Handler)
        except OSError:server=ThreadingHTTPServer(("127.0.0.1",0),app.Handler)
        port=server.server_port;threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        webview.settings["ALLOW_FILE_URLS"]=False
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"]=True
        webview.settings["ALLOW_DOWNLOADS"]=True
        storage=app.STATE_DIR/"webview-storage";storage.mkdir(mode=0o700,parents=True,exist_ok=True)
        webview.create_window("GhostFlow · AI Control",f"http://127.0.0.1:{port}/",width=1180,height=860,min_size=(650,460),text_select=True)
        kwargs={"private_mode":False,"storage_path":str(storage),"debug":False}
        if os.name=="nt":kwargs["gui"]="edgechromium"
        webview.start(**kwargs)
    finally:
        if server:server.shutdown();server.server_close();app.RPC.close()
    return 0

if __name__=="__main__":sys.exit(main())
