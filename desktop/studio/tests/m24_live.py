"""Ensaio com autorização explícita. Teclas na janela de desenvolvimento."""
import os
import sys
import time
import json
import psutil
from m24_native import APP, ROOT, window, key, user, godot_launch
sys.path.insert(0,str(APP.parent))
import sandbox24 as box


def test():
    if sys.argv[1:] != ["--authorized-live"] or not box.available():
        raise SystemExit("Falta a autorização")
    os.environ.update(TEMP=str(ROOT),TMP=str(ROOT))
    token, digest = box.issue()
    args = [str(box.GODOT),"--path",str(APP.parent/"cinematic"),"--windowed",
            "--resolution","1280x800","--log-file",str(ROOT/"live.log"),
            "res://m23.tscn","--","drive"]
    plan = godot_launch.popen(args,env=dict(os.environ,VV24_TOKEN=token,VV24_PROFILE=digest))
    try:
        # A janela pertence ao próprio processo Godot.
        class Parent:
            pid = os.getpid()
            poll = plan.poll
        h = window(Parent,"drive")
        time.sleep(2)
        def tap(k,t=0.15):
            key(h,ord(k),t)
        key(h,32)
        time.sleep(0.35)
        key(h,32)
        tap("W",1.3)
        tap("D",0.35)
        tap("W",1.2)
        tap("2")
        time.sleep(1.5)
        tap("3")
        xy = (330<<16)|840
        user.PostMessageW(h,513,1,xy)
        user.PostMessageW(h,514,0,xy)
        tap("F",1.2)
        tap("F")
        tap("L")
        tap("I")
        for i in range(5):
            time.sleep(2)
            if plan.poll() is not None: break
            procs = [psutil.Process(plan.pid),*psutil.Process(plan.pid).children()]
            print([(p.name(),round(p.memory_info().rss/1048576),round(sum(p.cpu_times()[:2]),2)) for p in procs],flush=True)
        tap("1")
        tap("S",1.7)
        tap("3")
        time.sleep(5)
        key(h,27)
        print(plan.wait(timeout=6))
    finally:
        if plan.poll() is None:
            plan.kill()
            plan.wait(timeout=5)
        godot_launch.remove_scratch(plan.godot_plan.root)


if __name__=="__main__":
    test()
