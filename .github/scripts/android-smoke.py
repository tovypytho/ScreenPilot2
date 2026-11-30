"""Exercise the actual consent and foreground service on a disposable CI emulator."""

import argparse
import re
import sqlite3
import tempfile
from pathlib import Path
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
            value = predicate()
            if value is not None and value is not False:
                return value
        except (ET.ParseError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
            pass
        time.sleep(1)
    raise AssertionError(description)


def nodes():
    shell("uiautomator", "dump", "/sdcard/screenpilot-qa.xml")
    return ET.fromstring(shell("cat", "/sdcard/screenpilot-qa.xml")).findall(".//node")


def has_tag(node, tag):
    return node.get("resource-id", "").endswith(tag)


def find_text(*labels):
    return next((node for node in nodes() if node.get("text", "").lower() in labels), None)


def tap(node):
    x1, y1, x2, y2 = map(int, re.findall(r"\d+", node.get("bounds", "")))
    shell("input", "tap", str((x1+x2)//2), str((y1+y2)//2))


def scroll_to(predicate, description):
    for _ in range(14):
        matches = [node for node in nodes() if predicate(node)]
        if matches:
            return matches[0]
        shell("input", "swipe", "500", "1540", "500", "790", "360")
    raise AssertionError(description)


def launch():
    shell("am", "start", "-W", "-n", ACTIVITY)
    for _ in range(6):
        try:
            node = find_text("activate screenpilot", "stop screenpilot")
            if node is not None:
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


def app_file(path):
    return subprocess.run(["adb", "exec-out", "run-as", PACKAGE, "cat", path],
                          check=True, capture_output=True, timeout=45).stdout


def history_fixture(seed):
    database = "databases/screen_pilot_database"
    with tempfile.TemporaryDirectory() as directory:
        local = Path(directory) / "history.db"
        local.write_bytes(app_file(database))
        for suffix in ("-wal", "-shm"):
            try:
                content = app_file(database + suffix)
            except subprocess.CalledProcessError:
                continue
            Path(str(local) + suffix).write_bytes(content)
        with sqlite3.connect(local) as connection:
            if seed:
                connection.execute("PRAGMA journal_mode=DELETE")
                connection.execute(
                    """INSERT INTO history_entries
                    (answerIndex, modelName, timestamp, requestDurationMs, httpStatus,
                     imageCount, captureMode, keyAttempts, sameKeyRetries, failoverUsed,
                     questionType, answerText)
                    VALUES (0, 'qa-model', 1, 1, 200, 1, 'Single', 1, 0, 0,
                            'FREE_RESPONSE', 'screenpilot-upgrade-fixture')"""
                )
            else:
                result = connection.execute(
                    "SELECT answerText FROM history_entries WHERE modelName = 'qa-model'"
                ).fetchone()
                assert result == ("screenpilot-upgrade-fixture",), result
        if seed:
            remote = "/data/local/tmp/screenpilot-qa-history.db"
            adb("push", str(local), remote)
            shell("run-as", PACKAGE, "cp", remote, database)
            shell("run-as", PACKAGE, "rm", "-f", database + "-wal", database + "-shm")


def verify_update(first, second):
    adb("install", first)
    shell("wm", "size", "1080x1920")
    shell("wm", "density", "420")
    shell("am", "start", "-W", "-n", ACTIVITY)
    tap(scroll_to(lambda node: has_tag(node, "gemini_effort_low"), "Low effort option not visible"))
    tap(wait_for("Save settings control missing", lambda: find_text("simpan pengaturan")))
    key_field = scroll_to(lambda node: node.get("class") == "android.widget.EditText" and
                          ("Gemini API Key" in node.get("text", "") or
                           "gemini_api_key_field" in node.get("resource-id", "")),
                          "Gemini API key field missing")
    tap(key_field)
    shell("input", "text", "screenpilot-qa-fixture-key")
    shell("input", "keyevent", "KEYCODE_BACK")
    submit = scroll_to(lambda node: node.get("text", "").startswith("Submit to Selected Slot"),
                       "Slot save control missing")
    tap(submit)

    secure_path = "shared_prefs/secure_prefs.xml"
    persisted_path = "files/datastore/screen_pilot_prefs.preferences_pb"

    def encrypted_slot():
        raw = app_file(secure_path)
        return next((entry.text for entry in ET.fromstring(raw)
                     if entry.get("name") == "gemini_key_slot_1"), None)

    encrypted = wait_for("Keystore slot was not saved", encrypted_slot)
    assert encrypted and "screenpilot-qa-fixture-key" not in encrypted
    wait_for("Effort was not saved", lambda: b"gemini_effort" in app_file(persisted_path) and b"LOW" in app_file(persisted_path))
    shell("am", "force-stop", PACKAGE)
    history_fixture(seed=True)
    before = app_file(persisted_path)
    adb("install", "-r", second)
    assert encrypted == encrypted_slot(), "Stored Gemini slot changed during update"
    assert app_file(persisted_path) == before, "DataStore changed during update"
    history_fixture(seed=False)
    shell("am", "start", "-W", "-n", ACTIVITY)
    scroll_to(lambda node: has_tag(node, "gemini_effort_low"), "Effort control missing after reopening")
    tap(scroll_to(lambda node: has_tag(node, "check_key_slot_1"), "Saved key slot missing"))
    data = wait_for("App did not finish checking the upgraded key slot",
                    lambda: next((node.get("text") for node in nodes()
                                  if node.get("text", "").startswith("Dicek:")), None))
    assert "Empty key" not in data, "App could not decrypt the persisted slot after upgrade"
    print("PASS: adb install -r preserved preferences, decryptable key slot and Room history fixture",
          flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("apk")
    parser.add_argument("--previous-apk")
    parser.add_argument("--soak-minutes", type=int, choices=(0, 30), default=0)
    args = parser.parse_args()
    if args.previous_apk:
        verify_update(args.previous_apk, args.apk)
        return
    adb("install", args.apk)
    shell("appops", "set", PACKAGE, "SYSTEM_ALERT_WINDOW", "allow")
    shell("pm", "grant", PACKAGE, "android.permission.POST_NOTIFICATIONS")
    shell("svc", "power", "stayon", "true")
    shell("settings", "put", "system", "screen_off_timeout", "2147483647")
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
    launch()
    task_dump = shell("dumpsys", "activity", "activities")
    task = re.search(re.escape(ACTIVITY) + r"\s+t(\d+)\b", task_dump)
    assert task is not None, "ScreenPilot task ID missing"
    # Remove the app's task using the system task manager on the disposable emulator.
    shell("am", "stack", "remove", task.group(1))
    wait_for("Android task removal did not reach the running service",
             lambda: "onTaskRemoved: MainActivity swiped away" in shell(
                 "logcat", "-d", "-s", "ScreenCaptureService:D"))
    shell("input", "keyevent", "KEYCODE_HOME")
    assert_active()
    print("PASS: consent cancellation, full-display consent, app switching, rotation and Recent Apps", flush=True)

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
    if shell("getprop", "ro.build.version.sdk").strip() == "35":
        # Powering off an emulator without a configured lock screen does not lock it.
        shell("locksettings", "set-pin", "2468")
        shell("settings", "put", "secure", "lock_screen_lock_after_timeout", "0")
        shell("svc", "power", "stayon", "false")
        shell("input", "keyevent", "KEYCODE_SLEEP")
        wait_for("The emulator did not lock",
                 lambda: "mKeyguardShowing=true" in shell("dumpsys", "activity", "activities"))
        wait_for("Android 15 screen lock did not stop projection", lambda: not foreground())
        wait_for("Android 15 screen lock left an overlay attached", lambda: not overlay())
        print("PASS: Android 15 lock screen ended projection and cleaned up overlay", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        for args in (("activity", "activities"), ("activity", "services", PACKAGE),
                     ("media_projection",)):
            try:
                print(shell("dumpsys", *args)[-14000:], flush=True)
            except subprocess.SubprocessError:
                pass
        try:
            print(shell("logcat", "-d", "-t", "120", "AndroidRuntime:E", "ScreenCaptureService:D", "*:S"),
                  flush=True)
        except subprocess.SubprocessError:
            pass
        raise
