#!/usr/bin/env python3
import sys
import os
import json

STATE_DIR = os.path.expanduser("~/diy-clawd")
STATE_FILE = os.path.join(STATE_DIR, "state.txt")

EVENT_TO_STATE = {
    "SessionStart": "idle",
    "SessionEnd": "idle",
    "UserPromptSubmit": "thinking",
    "PreToolUse": "working",
    "PostToolUse": "working",
    "Stop": "done",
    "Notification": "notify",
    "PermissionRequest": "notify",
}


def read_hook_input() -> dict:
    try:
        raw = sys.stdin.read()
        return json.loads(raw) if raw.strip() else {}
    except Exception:
        return {}


def write_state(state: str) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp_path = STATE_FILE + ".tmp"
    with open(tmp_path, "w") as f:
        f.write(state)
    os.replace(tmp_path, STATE_FILE)


def main() -> None:
    data = read_hook_input()
    event = data.get("hook_event_name")
    if not event and len(sys.argv) > 1:
        event = sys.argv[1]

    state = EVENT_TO_STATE.get(event)
    if state is None:
        return

    write_state(state)


if __name__ == "__main__":
    main()
