#!/usr/bin/env python3
"""GhostFlow native GTK/WebKit desktop shell. All sign-ins use default browser."""
import os,pathlib,subprocess,sys,urllib.request,urllib.parse,json,time
import gi
gi.require_version("Gtk","3.0");gi.require_version("WebKit2","4.1")
from gi.repository import Gtk, Gio, GLib, WebKit2
ROOT=pathlib.Path(__file__).resolve().parent
DATA=pathlib.Path.home()/".local/share/codex-usage-studio"
URL="http://127.0.0.1:8765/"
AUTH={"auth.openai.com","auth0.openai.com","chatgpt.com","www.chatgpt.com","accounts.openai.com"}

def healthy():
    try:
        with urllib.request.urlopen(URL+"health",timeout=.4) as r:return json.load(r).get("app")=="Codex Usage Studio"
    except Exception:return False

class Desktop(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="io.local.ghostflow",flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.win=None;self.server=None;self.started=time.monotonic()
    def do_activate(self):
        if self.win:self.win.present();return
        self.win=Gtk.ApplicationWindow(application=self,title="GhostFlow · AI Control")
        self.win.set_default_size(1180,860)
        try:self.win.set_icon_from_file(str(ROOT/"web/icon.svg"))
        except GLib.Error:pass
        for sub in ("desktop-data","desktop-cache"):
            directory=DATA/sub;directory.mkdir(mode=0o700,parents=True,exist_ok=True);os.chmod(directory,0o700)
        mgr=WebKit2.WebsiteDataManager(base_data_directory=str(DATA/"desktop-data"),base_cache_directory=str(DATA/"desktop-cache"))
        self.context=WebKit2.WebContext.new_with_website_data_manager(mgr)
        self.web=WebKit2.WebView.new_with_context(self.context)
        self.web.connect("decide-policy",self.policy)
        self.web.connect("permission-request",self.permission)
        self.web.connect("load-changed",self.loaded)
        self.context.connect("download-started",self.download)
        self.win.add(self.web);self.win.show_all()
        self.web.load_html("<html><body style='background:#09121b;color:#a1eacb;font-family:sans-serif;padding:40px'><h1>GhostFlow</h1><p>Connexion au moteur local…</p></body></html>",None)
        if not healthy():
            self.server=subprocess.Popen([sys.executable,str(ROOT/"app.py")],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,cwd=ROOT)
        self.started=time.monotonic();GLib.timeout_add(300,self.wait_ready)
    def wait_ready(self):
        if healthy():self.web.load_uri(URL);return False
        if time.monotonic()-self.started>12:
            self.web.load_html("<html><body style='background:#09121b;color:white;font-family:sans-serif;padding:40px'><h1>GhostFlow</h1><p>Le moteur local ne répond pas. Ferme et relance GhostFlow.</p></body></html>",None);return False
        return True
    def loaded(self,view,event):
        if event==WebKit2.LoadEvent.FINISHED and (view.get_uri() or "").startswith(URL):
            print("GhostFlow native window loaded",flush=True)
    def policy(self,view,decision,kind):
        if kind not in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION,WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):return False
        try:
            action=decision.get_navigation_action();uri=action.get_request().get_uri() or "";parts=urllib.parse.urlsplit(uri)
            local=parts.scheme=="http" and parts.hostname=="127.0.0.1" and parts.port==8765
            if local or uri.startswith(("about:","data:","blob:http://127.0.0.1:8765/")):
                if kind==WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:decision.ignore();return True
                return False
            if parts.scheme=="https" and parts.hostname in AUTH and action.is_user_gesture():
                Gio.AppInfo.launch_default_for_uri(uri,None)
            decision.ignore();return True
        except Exception:decision.ignore();return True
    def permission(self,view,request):
        if isinstance(request,WebKit2.NotificationPermissionRequest):
            d=Gtk.MessageDialog(transient_for=self.win,modal=True,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.YES_NO,text="Autoriser les alertes GhostFlow sur le bureau ?")
            d.format_secondary_text("Uniquement les seuils de quota et les tâches terminées. Aucune donnée envoyée.")
            response=d.run();d.destroy()
            if response==Gtk.ResponseType.YES:request.allow()
            else:request.deny()
            return True
        request.deny();return True
    def download(self,context,download):
        def destination(d,suggested):
            picker=Gtk.FileChooserDialog(title="Enregistrer l’export GhostFlow",parent=self.win,action=Gtk.FileChooserAction.SAVE)
            picker.add_buttons("Annuler",Gtk.ResponseType.CANCEL,"Enregistrer",Gtk.ResponseType.ACCEPT);picker.set_do_overwrite_confirmation(True)
            picker.set_current_name(pathlib.Path(suggested or "ghostflow.csv").name)
            if picker.run()==Gtk.ResponseType.ACCEPT:
                path=picker.get_filename();picker.destroy();d.set_destination(pathlib.Path(path).as_uri());return True
            picker.destroy();d.cancel();return True
        download.connect("decide-destination",destination)

if __name__=="__main__":sys.exit(Desktop().run(sys.argv))
