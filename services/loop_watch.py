"""Names the code that holds the event loop, because Discord gives a button only 3 seconds.

While synchronous work runs, the bot answers nobody. A small thread notices that the
loop stopped, notes where in the code it is, and the log gets one line afterwards:
duration and code positions, never values. Self-Test shows the longest pause.
"""
import asyncio
import logging
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

BEAT_SECONDS = 0.1
REPORT_SECONDS = 1.0  # a pause worth a log line
BUTTON_SECONDS = 2.0  # with the way to Discord and back, a click is lost from here on
ROOT = Path(__file__).resolve().parents[1]

_longest = (0.0, "")
_reported = 0


def _position(thread_id):
    """Innermost code positions of the bot and its Skills, without the standard library."""
    frame, found = sys._current_frames().get(thread_id), []
    while frame is not None and len(found) < 4:
        path = Path(frame.f_code.co_filename)
        if path.is_relative_to(ROOT) or any(part.startswith("gamerhq_skill") for part in path.parts):
            found.append(f"{path.parent.name}/{path.name}:{frame.f_lineno} {frame.f_code.co_name}")
        frame = frame.f_back
    return " < ".join(found) or "outside the bot code"


def _record(seconds, position):
    global _longest, _reported
    _reported += 1
    if seconds > _longest[0]:
        _longest = seconds, position
    log.warning("Event loop stood still for %.1fs at %s", seconds, position)


def summary():
    """(buttons can have expired, text for the Self-Test)"""
    seconds, position = _longest
    if not _reported:
        return False, f"No pause over {REPORT_SECONDS:.0f} second since the start."
    return seconds >= BUTTON_SECONDS, f"{_reported} pause(s) since the start, longest {seconds:.1f}s at {position}"


async def run():
    beat, held = time.monotonic(), ""
    stop, thread_id = threading.Event(), threading.get_ident()

    def watch():
        nonlocal held
        while not stop.wait(BEAT_SECONDS * 2):
            if not held and time.monotonic() - beat >= REPORT_SECONDS:
                held = _position(thread_id)

    threading.Thread(target=watch, name="loop-watch", daemon=True).start()
    try:
        while True:
            await asyncio.sleep(BEAT_SECONDS)
            now = time.monotonic()
            pause = now - beat - BEAT_SECONDS
            beat, position, held = now, held, ""
            if pause >= REPORT_SECONDS:
                _record(pause, position or "unknown position")
    finally:
        stop.set()
