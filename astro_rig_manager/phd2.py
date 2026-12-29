"""Port of start-phd2.py, behaviour unchanged (in-process instead of a python call)."""

from __future__ import annotations

import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any


def is_phd2_running(phd2_path: str) -> bool:
    """tasklist IMAGENAME filter, then case-sensitive substring of its text."""
    try:
        exe_name = Path(phd2_path).name
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {exe_name}"],
            capture_output=True,
            text=True,
            check=False,
        )
        return exe_name in result.stdout
    except Exception as e:
        print(f"Error checking if PHD2 is running: {e}")
        return False


def start_phd2(phd2_path: str) -> bool:
    if not Path(phd2_path).exists():
        print(f"Error: PHD2 executable not found at: {phd2_path}")
        return False
    try:
        print(f"Starting PHD2 from: {phd2_path}")
        subprocess.Popen([phd2_path], shell=True)
        return True
    except Exception as e:
        print(f"Error starting PHD2: {e}")
        return False


def wait_for_phd2_server(
    host: str = "localhost", port: int = 4400, timeout: float = 30
) -> bool:
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1)
            result = sock.connect_ex((host, port))
            sock.close()
            if result == 0:
                print("PHD2 server is ready")
                return True
        except Exception:
            pass
        time.sleep(1)
    print(f"Timeout waiting for PHD2 server on {host}:{port}")
    return False


def connect_equipment(
    guider: Any,
    profile_name: str,
    guider_error: type[BaseException],
    timeout: float = 30,
) -> bool:
    """ConnectEquipment in a daemon thread, 30 s cap, a timeout counts as success."""
    box: dict[str, Any] = {"success": False, "exception": None, "completed": False}

    def _connect() -> None:
        try:
            guider.ConnectEquipment(profile_name)
            time.sleep(2)
            box["success"] = True
        except guider_error as e:
            if "connected" in str(e).lower():
                box["success"] = True
            else:
                box["exception"] = e
        except Exception as e:
            box["exception"] = e
        finally:
            box["completed"] = True

    print(f"Connecting equipment using profile: {profile_name} (timeout: {timeout}s)")
    t = threading.Thread(target=_connect, daemon=True)
    t.start()
    t.join(timeout=timeout)
    if not box["completed"]:
        print(
            f"Warning: Equipment connection timed out after {timeout} seconds "
            "(popup may be blocking)"
        )
        print("Continuing anyway - connection thread will be orphaned")
        return True
    if box["success"]:
        print("Equipment connection command sent successfully")
        return True
    if box["exception"]:
        print(f"Error connecting equipment: {box['exception']}")
    return False


def run(
    path: str,
    profile: str,
    host: str = "localhost",
    port: int = 4400,
    startup_timeout: float = 30,
) -> int:
    """Return the exit code start-phd2.py would return (0 ok, 1 failed)."""
    try:
        from phd2client.guider import Guider, GuiderError
    except ImportError:
        print(
            "Error: phd2client library not found. Install with: pip install phd2client"
        )
        return 1

    if not is_phd2_running(path):
        if not start_phd2(path):
            print("Failed to start PHD2")
            return 1
        if not wait_for_phd2_server(host, port, startup_timeout):
            print("PHD2 started but server not ready")
            return 1
    else:
        print("PHD2 is already running")
        if not wait_for_phd2_server(host, port, timeout=5):
            print("Warning: PHD2 is running but server may not be ready")

    try:
        print(f"Connecting to PHD2 at {host}")
        try:
            guider = Guider(host, connect=True)
        except TypeError:
            guider = Guider(host)
            guider.Connect()
    except Exception as e:
        print(f"Failed to connect to PHD2: {e}")
        return 1

    try:
        if not connect_equipment(guider, profile, GuiderError):
            print("Failed to connect equipment")
            return 1
    finally:
        try:
            if hasattr(guider, "Disconnect"):
                guider.Disconnect()
        except Exception:
            pass
    print("PHD2 is ready with equipment connected")
    return 0
