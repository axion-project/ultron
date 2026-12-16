#!/usr/bin/env python3
# ~/.ultron/cli.py
import os, sys, subprocess, signal, time
from pathlib import Path

# Fixed path to the ultron directory
ROOT = Path("/data/data/com.termux/files/home/.ultron")
PID_FILE = ROOT / "pid.txt"
LOG_FILE = ROOT / "server.log"
SERVER = ROOT / "server.py"

def start():
    if PID_FILE.exists():
        pid = int(PID_FILE.read_text().strip())
        try:
            os.kill(pid, 0)
            print(f"⚡ Already running (PID {pid})")
            return
        except OSError:
            pass
    
    log = open(LOG_FILE, "a")
    proc = subprocess.Popen(
        [sys.executable, "-u", str(SERVER)],
        stdout=log, stderr=log,
        cwd=ROOT,
        start_new_session=True,
    )
    PID_FILE.write_text(str(proc.pid))
    print(f"🚀 Ultron started (PID {proc.pid}) on http://localhost:8250")
    print(f"📝 Logs: {LOG_FILE}")

def stop():
    if not PID_FILE.exists():
        print("⚠️  Not running")
        return
    pid = int(PID_FILE.read_text().strip())
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
        print(f"🛑 Stopped (PID {pid})")
    except ProcessLookupError:
        print("⚠️  Process already gone")
    finally:
        PID_FILE.unlink(missing_ok=True)

def status():
    if PID_FILE.exists():
        pid = int(PID_FILE.read_text().strip())
        try:
            os.kill(pid, 0)
            print(f"✅ Running (PID {pid}) — http://localhost:8250")
            return
        except OSError:
            pass
    print("❌ Stopped")

def logs(follow: bool = False):
    if follow:
        os.system(f"tail -f {LOG_FILE}")
    else:
        try:
            print(LOG_FILE.read_text()[-5000:])
        except:
            print("No logs yet")

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    {"start": start, "stop": stop, "status": status, "logs": lambda: logs(False), "follow": lambda: logs(True)}.get(cmd, status)()