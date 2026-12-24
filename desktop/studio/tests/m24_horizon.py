"""Um ensaio em janela nativa, apenas com autorização suplementar."""
import sys
import time
from m24_native import Launcher, key, os, window, user
import visual24

if __name__=="__main__":
    if sys.argv[1:]!=["--approved-one-trial"]:
        raise SystemExit(2)
    visual24.sandbox.prepare()
    os.environ.update(TEMP=str(visual24.ROOT),TMP=str(visual24.ROOT))
    sys.argv.append("--evidence")
    proc = Launcher(visual24.launch,"drive")
    handle = window(proc,"drive")
    try:
        time.sleep(1.3)
        def tap(k,hold=0.16):
            key(handle,ord(k),hold)
        tap("W",1.3)
        tap("D",0.31)
        tap("W",1.05)
        tap("2")
        time.sleep(1.3)
        tap("3")
        xy = (410<<16)|978
        user.PostMessageW(handle,513,1,xy)
        user.PostMessageW(handle,514,0,xy)
        time.sleep(1)
        tap("F",3.1)
        tap("F")
        tap("L")
        time.sleep(4)
        tap("1")
        tap("S",1.5)
        tap("3")
        time.sleep(10)
        key(handle,32)
        time.sleep(1)
        key(handle,32)
        time.sleep(3)
    finally:
        key(handle,27)
        print(proc.wait(timeout=6))
