"""Percurso real no WebView2 de desenvolvimento sem anfitriões de domínio."""
import argparse
import os
from pathlib import Path
import socket
import tempfile
import subprocess

from playwright.sync_api import sync_playwright, expect
import studio_launch
from m21_explore import journey

CACHE = Path("D:/Dev/BuildCache")
EXE = CACHE / "vv-m20-resume/studio-exec-check/debug/vv-studio.exe"


def run(out, interactive=False):
    out.mkdir(exist_ok=True, parents=True)
    if not EXE.resolve().is_relative_to(CACHE.resolve()) or studio_launch.embedded_identifiers(EXE) != {studio_launch.DEV_IDENTIFIER}:
        raise studio_launch.IsolationError("Expected the development binary in the build cache")
    empty = Path(tempfile.mkdtemp(dir=out, prefix="empty-"))
    env = {**os.environ, **{f"VVLAB_{k}": str(empty) for k in
                           ("CLAIMS", "EVIDENCE", "DOMAINS", "ENVIRONMENTS")}}
    env["VVLAB_EXEC"] = str(empty / "disabled.exe")
    env.pop(studio_launch.BROWSER_ARGUMENTS, None)
    if interactive:
        proc = studio_launch.launch(str(EXE), env, None, allow_release=False, wait_seconds=0)
        try:
            if proc.wait() != 0:
                raise RuntimeError("Studio terminated unexpectedly")
        finally:
            studio_launch.stop(proc)
        return
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = studio_launch.launch(str(EXE), env, port, allow_release=False)
    try:
        plan = proc.launch_plan
        assert proc.poll() is None, proc.returncode
        assert Path(plan.env[studio_launch.ENV_LAUNCH] + ".used").is_file()
        assert all(Path(plan.env[k]).resolve().is_relative_to(Path(plan.token_dir).resolve())
                   for k in (*studio_launch.SCRATCH_VARIABLES, "APPDATA", "LOCALAPPDATA"))
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=6000)
            page = browser.contexts[0].pages[0]
            page.set_default_timeout(5000)
            page.on("console", lambda m: print(m.text[:160]) if m.type == "error" else None)
            page.wait_for_function("!!window.__TAURI__")
            info = page.evaluate("window.__TAURI__.core.invoke('app_info')")
            assert Path(os.path.expandvars(info["library"])).resolve() == Path(plan.env["VVLAB_LIBRARY"]).resolve()
            page.locator('#offline-explore').click()
            view = page.frame_locator('#view-explore iframe')
            view.locator('#setup .primary').click()
            def drive(key):
                pos = view.locator('#coords').inner_text()
                page.keyboard.down(key)
                try:
                    expect(view.locator('#coords')).not_to_have_text(pos, timeout=1600)
                finally:
                    page.keyboard.up(key)
                print(key, pos, view.locator('#coords').inner_text())
            drive('ArrowRight')
            view.locator('[data-mode=assist]').click()
            drive('ArrowUp')
            view.locator('#wind').press('End')
            drive('ArrowLeft')
            view.locator('#restart').click()
            journey(view)
            page.screenshot(path=out / 'native.png')
            view.locator('#file').set_input_files(out / 'recorded.json')
            expect(view.locator('#summary')).to_contain_text('Apenas leitura')
            expect(view.locator('#native-check')).to_contain_text('Rust')
            expect(view.locator('#resume')).to_be_disabled()
            view.locator('#speed').select_option('4')
            view.locator('#events .fault').click()
            expect(view.locator('#status')).to_contain_text('Imobilizado')
            view.locator('#inspect').click()
            expect(view.locator('#analysis')).to_contain_text('Perda de tração')
            page.screenshot(path=out / 'native-recording.png')
            print("WebView2, identity, token, directories, journey OK")
    finally:
        if proc.poll() is None:
            subprocess.run(["powershell", "-NoProfile", "-Command",
                            f"(Get-Process -Id {proc.pid}).CloseMainWindow()"], timeout=8, check=True)
            try:
                proc.wait(timeout=10)
            finally:
                studio_launch.stop(proc)
        else:
            studio_launch.stop(proc)
        print("Studio exit", proc.returncode)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=CACHE / "vv-play/m22")
    parser.add_argument("--interactive", action="store_true")
    args = parser.parse_args()
    if not args.out.resolve().is_relative_to(CACHE.resolve()):
        parser.error("Use a dedicated build cache folder")
    run(args.out.resolve(), args.interactive)
