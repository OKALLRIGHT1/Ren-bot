"""Own the paired client's SSH tunnel for the lifetime of a remote Qt client session.

Automatically reconnects the SSH tunnel on network drops and seamlessly respawns
the Qt client inside the existing live tunnel when the user clicks "Restart Client".
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time

import psutil

RESTART_EXIT_CODE = 100


def forwarding_args(target: str, forwards: list[tuple[int, int]]) -> list[str]:
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_@.-]*", target):
        raise ValueError("Use a valid SSH host alias or user@host.")
    if len({local for local, _ in forwards}) != len(forwards):
        raise ValueError("Local forwarding ports must be distinct.")
    cmd = [
        "ssh.exe" if os.name == "nt" else "ssh",
        "-N",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "ConnectTimeout=8",
        "-o",
        "ServerAliveInterval=20",
        "-o",
        "ServerAliveCountMax=3",
    ]
    for local, remote in forwards:
        if not (1 <= local <= 65535 and 1 <= remote <= 65535):
            raise ValueError("Invalid port.")
        cmd.extend(["-L", f"127.0.0.1:{local}:127.0.0.1:{remote}"])
    return [*cmd, target]


def listening(pid: int) -> set[int]:
    return {
        c.laddr.port
        for c in psutil.net_connections(kind="tcp4")
        if c.pid == pid and c.status == psutil.CONN_LISTEN and c.laddr.ip == "127.0.0.1"
    }


def run(command, ports, qt_command, *, spawn=subprocess.Popen, listeners=listening) -> int:
    qt = None
    retry = 1
    failures = 0
    while qt is None or qt.poll() is None:
        ssh = spawn(
            command,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        started = time.monotonic()
        try:
            while ssh.poll() is None and time.monotonic() - started < 12:
                if qt is not None and qt.poll() is not None:
                    if qt.returncode == RESTART_EXIT_CODE:
                        qt = None
                    else:
                        return qt.returncode
                if ports.issubset(listeners(ssh.pid)):
                    if qt is None:
                        qt = spawn(qt_command)
                    while ssh.poll() is None:
                        try:
                            rc = qt.wait(timeout=1)
                        except subprocess.TimeoutExpired:
                            continue
                        if rc == RESTART_EXIT_CODE:
                            qt = spawn(qt_command)
                            continue
                        return rc
                    break
                time.sleep(0.2)
        finally:
            if ssh.poll() is None:
                ssh.terminate()
                ssh.wait(timeout=5)
        if qt is None:
            failures += 1
            if failures >= 3:
                print(
                    "SSH 隧道未就绪，请检查 SSH 免密配置、主机指纹与端口占用。"
                    "如果已有外部隧道，可直接运行 boot.py --connect-qt。",
                    file=sys.stderr,
                    flush=True,
                )
                return 1
        if time.monotonic() - started >= 60:
            retry = 1
        print(f"SSH 连接已中断，{retry} 秒后重试。", file=sys.stderr, flush=True)
        if qt is None:
            time.sleep(retry)
        else:
            try:
                rc = qt.wait(timeout=retry)
                if rc == RESTART_EXIT_CODE:
                    qt = None
                else:
                    return rc
            except subprocess.TimeoutExpired:
                pass
        retry = min(30, retry * 2)
    return qt.returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Live2D-Suzu v2.0 remote Qt client supervisor")
    parser.add_argument("--target", required=True, help="SSH host alias or user@host")
    parser.add_argument(
        "--forward",
        nargs=2,
        type=int,
        action="append",
        required=True,
        metavar=("LOCAL_PORT", "REMOTE_PORT"),
    )
    parser.add_argument("--with-live2d", action="store_true")
    args = parser.parse_args()
    os.environ["SUZU_CLIENT_SUPERVISED"] = "1"
    qt = [sys.executable, "-B", "boot.py", "--connect-qt"]
    if args.with_live2d:
        qt.append("--with-live2d")
    sys.exit(run(forwarding_args(args.target, args.forward), {p for p, _ in args.forward}, qt))
