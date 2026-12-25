"""Interação Win32 dirigida apenas às janelas dos processos filhos de desenvolvimento."""
import ctypes
import os
import json
import tempfile
import godot_launch
from ctypes import wintypes as w
from pathlib import Path
import sys
import threading
import time

import psutil

user = ctypes.windll.user32
APP = Path(__file__).resolve().parents[2] / "travessia.py"
ROOT = Path("D:/Dev/BuildCache/vv-play/m24")
sys.path.insert(0, str(APP.parent))


class Launcher(threading.Thread):
    """Corre um lançador neste processo. O Godot só arranca por godot_launch e fica como filho direto."""
    pid = os.getpid()

    def __init__(self, action, *args):
        super().__init__(daemon=True)
        self.action, self.args, self.code = action, args, None
        self.start()

    def run(self):
        code = 1
        try:
            code = self.action(*self.args)
        finally:
            self.code = code

    def poll(self):
        return None if self.is_alive() else self.code

    def wait(self, timeout):
        self.join(timeout)
        if self.is_alive():
            raise TimeoutError("O lançador não terminou")
        return self.code


def window(process, kind):
    limit = time.monotonic()+14
    while time.monotonic() < limit and process.poll() is None:
        for child in psutil.Process(process.pid).children():
            try:
                match = child.name().startswith("Godot_v4") and kind in child.cmdline()
            except psutil.NoSuchProcess:
                continue
            if not match:
                continue
            found = []
            @ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
            def visit(hwnd,_):
                pid = w.DWORD()
                user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
                name = ctypes.create_unicode_buffer(256)
                user.GetWindowTextW(hwnd,name,256)
                if pid.value==child.pid and "VV Lab Cinematic Dev" in name.value:
                    found.append(hwnd)
                return True
            user.EnumWindows(visit,0)
            if found:
                return found[0]
        time.sleep(0.2)
    raise RuntimeError(kind)


def key(handle, vk, hold=0.1):
    code = user.MapVirtualKeyW(vk,0)<<16 | 1
    user.PostMessageW(handle,256,vk,code)
    time.sleep(hold)
    user.PostMessageW(handle,257,vk,code | 0xc0000000)
    time.sleep(0.16)


def replay_only():
    # O menu sem aprovação tem as duas opções de condução desativadas.
    if (ROOT / "approved.txt").exists():
        raise RuntimeError("Verificação exclusiva do menu bloqueado")
    import travessia
    proc = Launcher(travessia.interactive)
    try:
        menu = window(proc,"menu")
        time.sleep(0.6)
        key(menu,9)
        key(menu,13)
        replay = window(proc,"explore")
        for vk in (32,38,9,67,82,27):
            key(replay,vk)
        key(window(proc,"menu"),27)
        assert proc.wait(timeout=6)==0
        print("Menu, reprodução, regresso e saída confirmados")
    finally:
        if proc.poll() is None:
            for child in psutil.Process(proc.pid).children():
                if child.name().startswith("Godot_v4"):
                    child.kill()
            proc.wait(timeout=6)


def interrupted():
    source = Path("D:/Dev/Artifacts/vv-lab/m23/trial.jsonl")
    frames = [json.loads(line) for line in source.read_bytes().splitlines()[:5]]
    with tempfile.NamedTemporaryFile(dir=ROOT/"recordings",suffix=".fixture",delete=False) as f:
        f.write(b'{"schema":"vv-recreational.v1","scientific":false}\n')
        for pair in frames:
            pair["frame"].update(yaw_deg=0,speed_mm_s=0)
            f.write(json.dumps(pair).encode()+b"\n")
        f.write(b'{"frame":')
    try:
        log = ROOT/"recovery.log"
        godot = "D:/vv-lab-tools/godot-4.7.2/bin/Godot_v4.7.2-stable_win64.exe"
        os.environ.update(TEMP=str(ROOT),TMP=str(ROOT))
        result = godot_launch.run([godot,"--path",str(APP.parent/"cinematic"),
            "--windowed","--resolution","1152x720","--quit-after","110",
            "--log-file",str(log),"res://m23.tscn","--","inspect"],
            env=dict(os.environ,VV24_FILE=f.name),timeout=15)
        assert result.returncode==0 and "ERROR:" not in log.read_text("utf8")
        assert "RECOVERED 5" in log.read_text("utf8")
        print("Recuperação parcial no Godot OK")
    finally:
        Path(f.name).unlink()


if __name__ == "__main__":
    interrupted()
    replay_only()
