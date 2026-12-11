"""Read the Windows clipboard aloud with Piper. Run again while speaking to stop."""

import argparse
import fcntl
import json
import os
import re
import signal
import socket
import subprocess
import sys

POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
STATE = f"/tmp/say-clip-{os.getuid()}.pid"
RATE = "22050"  # sample rate of the voice model
SOCKET = f"/run/user/{os.getuid()}/say-clip.sock"  # see serve.py
# without --latency-msec paplay buffers well over a second before any sound
PAPLAY = [
    "paplay",
    "--raw",
    f"--rate={RATE}",
    "--channels=1",
    "--format=s16le",
    "--latency-msec=60",
]

LIST_ITEM = re.compile(r"^\s*(?:[-*+•●]|\d+[.)])\s+")


def clipboard():
    # WSLg mirrors the Windows clipboard and is far quicker than PowerShell.
    try:
        fast = subprocess.run(
            ["xclip", "-selection", "clipboard", "-t", "UTF8_STRING", "-o"],
            env={**os.environ, "DISPLAY": os.environ.get("DISPLAY") or ":0"},
            capture_output=True,
            check=True,
            timeout=2,
        ).stdout
        if fast.strip():
            return fast.decode("utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        pass  # fall back to asking Windows
    command = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-Clipboard -Raw"
    )
    out = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
    ).stdout
    return out.decode("utf-8", errors="replace")


def inline(text):
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)  # links, images
    text = re.sub(r"https?://[^\s)>\]]*[^\s)>\].,;:!?]", "link", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\*+|~~", "", text)
    text = re.sub(r"(?<!\w)_+|_+(?!\w)", "", text)  # keeps snake_case
    text = text.replace("→", " to ").replace("->", " to ")
    text = re.sub(r"[\U0001F000-\U0001FAFF─-➿]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def speakable(markdown):
    """Turn markdown into one sentence per line."""
    blocks = []
    paragraph = []

    def flush():
        if paragraph:
            blocks.append(" ".join(paragraph))
            paragraph.clear()

    in_code = False
    for line in markdown.replace("\r", "").split("\n"):
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            flush()
            if not in_code:
                blocks.append("Code block skipped.")
            in_code = not in_code
        elif in_code:
            continue
        elif not stripped or re.fullmatch(r"[|\s:=*_-]+", stripped):
            flush()  # blank lines, rules, table separators
        elif stripped.startswith("|"):
            flush()
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            blocks.append(", ".join(c for c in cells if c))
        elif stripped.startswith("#"):
            flush()
            blocks.append(stripped.lstrip("# "))
        elif LIST_ITEM.match(line):
            flush()
            paragraph.append(LIST_ITEM.sub("", line).strip())
        else:
            paragraph.append(stripped.lstrip("> "))  # rejoins wrapped lines
    flush()

    sentences = []
    for block in blocks:
        text = inline(block)
        if not text:
            continue
        if not text.endswith((".", "!", "?", ":", ";", ",")):
            text += "."
        sentences += re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text)
    return "\n".join(sentences)


def stop_running(state):
    """Stop another say-clip if one holds the lock. True if there was one."""
    try:
        fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        state.seek(0)
        pid = state.read().strip()
        if pid:
            try:
                os.killpg(int(pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
        return True


def speak(text, voice, speed):
    os.environ.setdefault("PULSE_SERVER", "unix:/mnt/wslg/PulseServer")
    try:
        with socket.socket(socket.AF_UNIX) as server:
            server.connect(SOCKET)
            request = {"text": text, "voice": voice, "speed": speed}
            server.sendall(json.dumps(request).encode())
            server.shutdown(socket.SHUT_WR)
            return subprocess.run(PAPLAY, stdin=server.fileno()).returncode
    except OSError:
        pass  # service not running: load the voice ourselves, which is slower
    piper = subprocess.Popen(
        [
            "piper",
            "--model",
            f"{os.environ['SAY_CLIP_VOICES']}/{voice}.onnx",
            "--length-scale",
            str(1 / speed),
            "--sentence-silence",
            "0.25",
            "--output-raw",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    player = subprocess.Popen(PAPLAY, stdin=piper.stdout)
    piper.stdout.close()
    piper.stdin.write(text.encode() + b"\n")
    piper.stdin.close()
    return player.wait() or piper.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stdin", action="store_true", help="read stdin instead")
    parser.add_argument("--print", action="store_true", help="show text, no audio")
    parser.add_argument("--stop", action="store_true", help="only stop playback")
    parser.add_argument(
        "--speed",
        type=float,
        default=float(os.environ.get("SAY_CLIP_SPEED", "1.0")),
        help="1.0 is the natural pace, which is the default",
    )
    parser.add_argument(
        "--voice",
        choices=["mike"],
        default=os.environ.get("SAY_CLIP_VOICE", "mike"),
    )
    args = parser.parse_args()
    if args.speed <= 0:
        parser.error("--speed must be above 0")

    if args.print:
        print(speakable(sys.stdin.read() if args.stdin else clipboard()))
        return 0

    with open(STATE, "a+") as state:
        if stop_running(state) or args.stop:
            return 0
        try:
            os.setpgrp()  # so one signal stops us, piper and paplay
        except PermissionError:
            pass  # already a group leader
        state.truncate(0)
        state.write(str(os.getpgrp()))
        state.flush()

        text = speakable(sys.stdin.read() if args.stdin else clipboard())
        if not text:
            text = "The clipboard has no text."
        return speak(text, args.voice, args.speed)


if __name__ == "__main__":
    sys.exit(main())
