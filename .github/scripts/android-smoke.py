"""Exercise the actual consent and foreground service on a disposable CI emulator."""

import argparse
import re
import subprocess
import time
import xml.etree.ElementTree as ET

PACKAGE = "com.aistudio.screenpilot.wpxvzl"
ACTIVITY = PACKAGE + "/com.example.MainActivity"


def adb(*args):
    return subprocess.run(["adb", *args], check=True, capture_output=True, text=True,
                          timeout=45).stdout


def shell(*args):
    return adb("shell", *args)


def wait_for(description, predicate, seconds=25):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if value := predicate():
                return value
        except (ET.ParseError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass
        time.sleep(1)
    raise AssertionError(description)


def nodes():
    shell("uiautomator", "dump", "/sdcard/screenpilot-qa.xml")
    return ET.fromstring(shell("cat", "/sdcard/screenpilot-qa.xml")).findall(".//node")


def find_text(*labels):
    return next((node for node in nodes() if node.get("text", "").lower() in labels), None)


def tap(node):
    x1, y1, x2, y2 = map(int, re.findall(r"\d+", node.get("bounds", "")))
    shell("input", "tap", str((x1+x2)//2), str((y1+y2)//2))


def launch():
    shell("am", "start", "-W", "-n", ACTIVITY)
    for _ in range(6):
        try:
            if node := find_text("activate screenpilot", "deactivate screenpilot"):
                return node
        except (ET.ParseError, subprocess.CalledProcessError):
            pass
        # Scroll past the permission card on small displays.
        shell("input", "swipe", "500", "1550", "500", "760", "300")
    raise AssertionError("ScreenPilot activation control missing")


def projection_dialog():
    tap(launch())
    return wait_for("System projection dialog did not open",
                    lambda: find_text("start now", "start recording", "share", "start sharing", "start"))


def foreground():
    return "isForeground=true" in shell("dumpsys", "activity", "services", PACKAGE)


def overlay():
    windows = shell("dumpsys", "window", "windows")
    return any("APPLICATION_OVERLAY" in window and PACKAGE in window
               for window in re.split(r"\n\s*Window #\d+", windows)[1:])


def activate():
    confirm = projection_dialog()
    choices = [node.get("text", "").lower() for node in nodes()]
    assert not any("single app" in label or "single application" in label
                   for label in choices), choices
    tap(confirm)
    wait_for("Projection foreground service did not start", foreground)
    wait_for("Overlay window did not attach", overlay)


def assert_active():
    assert foreground(), "Projection foreground service ended unexpectedly"
    assert overlay(), "ScreenPilot overlay disappeared"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("apk")
    parser.add_argument("--soak-minutes", type=int, choices=(0, 30), default=0)
    args = parser.parse_args()
    adb("install", args.apk)
    shell("appops", "set", PACKAGE, "SYSTEM_ALERT_WINDOW", "allow")
    shell("pm", "grant", PACKAGE, "android.permission.POST_NOTIFICATIONS")
    shell("wm", "size", "1080x1920")
    shell("wm", "density", "420")
    shell("input", "keyevent", "KEYCODE_WAKEUP")
    shell("wm", "dismiss-keyguard")

    projection_dialog()
    shell("input", "keyevent", "KEYCODE_BACK")
    wait_for("ScreenPilot did not return after consent cancellation",
             lambda: find_text("activate screenpilot"))
    assert not foreground(), "Denied consent started a foreground session"
    activate()

    shell("am", "start", "-W", "-a", "android.settings.SETTINGS")
    assert_active()
    shell("settings", "put", "system", "accelerometer_rotation", "0")
    for rotation in ("1", "0"):
        shell("settings", "put", "system", "user_rotation", rotation)
        time.sleep(2)
        assert_active()
    shell("input", "keyevent", "KEYCODE_HOME")
    assert_active()
    print("PASS: consent cancellation, full-display consent, app switching and rotation", flush=True)

    for _ in range(args.soak_minutes):
        time.sleep(60)
        assert_active()
    if args.soak_minutes:
        print(f"PASS: overlay and foreground service survived {args.soak_minutes} minutes", flush=True)

    shell("am", "stop-app", PACKAGE)
    wait_for("System stop left the foreground service active", lambda: not foreground())
    wait_for("System stop left the overlay attached", lambda: not overlay())
    activate()
    print("PASS: system stop, cleanup and reactivation with new consent", flush=True)


if __name__ == "__main__":
    main()
