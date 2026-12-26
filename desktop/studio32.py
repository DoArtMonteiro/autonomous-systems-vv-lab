"""Starts the development Studio on the Play page, with the playable simulation (M32).

The Studio is started through the isolated launcher (`studio/tests/studio_launch.py`): development
identity, scratch folders, single-use token. It is told where `horizonte28.py` and this Python are;
the installed Studio is never started or touched. Nothing here prepares, approves or revokes an
authorisation. The interface is compiled into the executable, so build again after changing it. The build folder is
the M31 one, reused to save disk space:

    $env:CARGO_TARGET_DIR='D:/Dev/BuildCache/vv-play/m31/studio-target'
    $env:TAURI_CONFIG=Get-Content desktop/studio/tauri.preview.conf.json -Raw
    cargo build --manifest-path desktop/Cargo.toml --offline --locked -p vv-studio
    python -B desktop/studio32.py
"""
import argparse
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "studio/tests"))
import studio_launch

EXE = Path("D:/Dev/BuildCache/vv-play/m31/studio-target/debug/vv-studio.exe")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exe", type=Path, default=EXE, help="development build of vv-studio.exe")
    args = parser.parse_args()
    if not args.exe.is_file():
        print(f"The development Studio is not built: {args.exe}\n\n{__doc__}", file=sys.stderr)
        return 1
    env = dict(os.environ, VVLAB_HORIZON=str(HERE / "horizonte28.py"), VVLAB_PYTHON=sys.executable)
    env.pop(studio_launch.BROWSER_ARGUMENTS, None)
    try:
        proc = studio_launch.launch(str(args.exe.resolve()), env, None, allow_release=False, wait_seconds=0)
    except studio_launch.IsolationError as error:
        print(f"Not started: {error}", file=sys.stderr)
        return 1
    try:
        return proc.wait()
    finally:
        studio_launch.stop(proc)


if __name__ == "__main__":
    sys.exit(main())
