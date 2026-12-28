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
                assert all(x in html for x in ("GhostFlow","promptStudio","taskReport","radar","detective","hourly","quickProfile","forecast"))
                assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
            with urllib.request.urlopen(base+"/app.js",timeout=4) as r:assert b"PromptStudio" in r.read()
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
