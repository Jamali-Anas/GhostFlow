#!/usr/bin/env python3
"""Run on the target OS. PyInstaller does not cross-compile."""
import os,pathlib,subprocess,sys,platform
ROOT=pathlib.Path(__file__).resolve().parent
if sys.platform not in ("win32","darwin"):
    print("Linux: use install-linux.sh for the lightweight native GTK application.");sys.exit(0)
args=[sys.executable,"-m","PyInstaller","--noconfirm","--clean","--windowed","--onedir","--name","GhostFlow","--add-data",str(ROOT/"web")+os.pathsep+"web","--hidden-import","radar","--collect-all","webview"]
if sys.platform=="win32":args+=["--icon",str(ROOT/"packaging/ghostflow.ico")]
else:args+=["--icon",str(ROOT/"packaging/ghostflow.icns"),"--osx-bundle-identifier","io.local.ghostflow"]
args+=[str(ROOT/"portable.py")]
subprocess.run(args,cwd=ROOT,check=True)
print("Built on",platform.system(),platform.machine(),"in",ROOT/"dist")
