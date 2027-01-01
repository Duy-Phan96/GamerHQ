"""Names the code that holds the event loop, because Discord gives a button only 3 seconds.

While synchronous work runs, the bot answers nobody. A small thread notices that the
loop stopped, notes where in the code it is, and the log gets one line afterwards:
duration, CPU time and code positions, never values. Self-Test shows the longest pauses.
Little CPU time in a long pause means the server gave the bot no time, for example
while an update is built; then the named code is not to blame.
"""
import asyncio
import logging
import re
import sys
import threading
import time
from collections import Counter
from pathlib import Path

log = logging.getLogger(__name__)

BEAT_SECONDS = 0.1
SHORT_SECONDS = 0.3  # several of these in a row also cost a click
REPORT_SECONDS = 1.0  # a pause worth a log line
TURN_SECONDS = 0.05  # background work lets others run this often
SHOWN = 3  # pauses in the Self-Test
BUTTON_SECONDS = 2.0  # with the way to Discord and back, a click is lost from here on
ROOT = Path(__file__).resolve().parents[1]

_longest = []  # (seconds, CPU seconds, position), one per position, longest first
_reported = 0
_started = None  # (clock, CPU) when the watch began
_held_seconds = 0.0
_places = Counter()  # seconds of all pauses from SHORT_SECONDS on, by code position
_answers = 0
_late_answers = 0
_slowest_answer = (0.0, 0.0)  # seconds after the click: answered, answer sent
_last_turn = 0.0


async def let_others_run():
    """For long work that never waits by itself. Never call it inside a database transaction."""
    global _last_turn
    if time.monotonic() - _last_turn >= TURN_SECONDS:
        await asyncio.sleep(0.005)  # a click takes several turns of the loop, sleep(0) gives one
        _last_turn = time.monotonic()


def _position(thread_id):
    """Innermost code positions of the bot and its Skills, without the standard library."""
    frame, found = sys._current_frames().get(thread_id), []
    while frame is not None and len(found) < 4:
        path = Path(frame.f_code.co_filename)
        if path.is_relative_to(ROOT) or any(part.startswith("gamerhq_skill") for part in path.parts):
            found.append(f"{path.parent.name}/{path.name}:{frame.f_lineno} {frame.f_code.co_name}")
        frame = frame.f_back
    return " < ".join(found) or "outside the bot code"


def _record(seconds, cpu, position):
    global _longest, _reported
    _reported += 1
    innermost = position.split(" < ")[0]
    same = next((entry for entry in _longest if entry[2].split(" < ")[0] == innermost), None)
    if same is None or seconds > same[0]:
        others = [entry for entry in _longest if entry is not same]
        _longest = sorted([*others, (seconds, cpu, position)], reverse=True)[:SHOWN]
    log.warning("Event loop stood still for %.1fs (CPU %.1fs) at %s", seconds, cpu, position)


def summary():
    """(buttons can have expired, text for the Self-Test)"""
    if not _reported:
        return False, f"No pause over {REPORT_SECONDS:.0f} second since the start."
    worst = "; ".join(f"{seconds:.1f}s (CPU {cpu:.1f}s) at " + " < ".join(position.split(" < ")[:2])
                      for seconds, cpu, position in _longest)
    return _longest[0][0] >= BUTTON_SECONDS, f"{_reported} pause(s) since the start, longest {worst}"


def load():
    """Share of time the bot could not answer since the start, and where it went."""
    if _started is None:
        return "Not measured yet."
    now = time.monotonic()
    elapsed = max(now - _started[0], 1.0)
    places = ", ".join(f"{place} {seconds:.0f}s" for place, seconds in _places.most_common(SHOWN))
    return (f"Stood still {100 * _held_seconds / elapsed:.0f}% of {elapsed / 60:.0f} min, "
            f"CPU {100 * (time.process_time() - _started[1]) / elapsed:.0f}%" + (f"; most: {places}" if places else ""))


def answers():
    """(a click was too late, text): from the click until Discord has the bot's first answer."""
    if not _answers:
        return False, "No button or command used since the start."
    done, sent = _slowest_answer
    return _late_answers > 0, (f"{_answers} since the start, {_late_answers} later than {BUTTON_SECONDS:.0f}s; "
                               f"slowest {done:.1f}s after the click (sent after {sent:.1f}s)")


def _since_click(url):
    """Seconds since the click whose first answer this request is. The address also holds a secret: never log it."""
    found = re.search(r"/interactions/(\d+)/[^/]+/callback$", url.path)
    return None if found is None else time.time() - ((int(found.group(1)) >> 22) + 1420070400000) / 1000


async def answer_started(_session, context, params):
    context.sent_after = _since_click(params.url)


async def answer_finished(_session, context, params):
    global _answers, _late_answers, _slowest_answer
    sent, done = getattr(context, "sent_after", None), _since_click(params.url)
    if sent is None or done is None:
        return
    _answers += 1
    _slowest_answer = max(_slowest_answer, (done, sent))
    if done >= BUTTON_SECONDS:
        _late_answers += 1
        log.warning("Button or command answered %.1fs after the click (sent after %.1fs)", done, sent)


async def run():
    global _started, _held_seconds
    _started = time.monotonic(), time.process_time()
    beat, cpu, held = time.monotonic(), time.thread_time(), ""
    stop, thread_id = threading.Event(), threading.get_ident()

    def watch():
        nonlocal held
        while not stop.wait(BEAT_SECONDS):
            if not held and time.monotonic() - beat >= BEAT_SECONDS + SHORT_SECONDS:
                held = _position(thread_id)

    threading.Thread(target=watch, name="loop-watch", daemon=True).start()
    try:
        while True:
            await asyncio.sleep(BEAT_SECONDS)
            now, used = time.monotonic(), time.thread_time()
            pause = now - beat - BEAT_SECONDS
            worked, cpu = used - cpu, used
            beat, position, held = now, held, ""
            if pause >= SHORT_SECONDS:
                _held_seconds += pause
                _places[(position or "unknown position").split(" < ")[0]] += pause
            if pause >= REPORT_SECONDS:
                _record(pause, worked, position or "unknown position")
    finally:
        stop.set()
