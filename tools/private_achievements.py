"""Turn a private JSON file with hidden achievements into the code for Discord.

    python -m tools.private_achievements hidden.json

Paste the code under ``/server dev`` → **Private Achievements**. Never commit the file or the code.
"""
import json
import sys
from pathlib import Path

from services import private_achievements


def main(arguments):
    if len(arguments) != 1:
        raise SystemExit(__doc__)
    print(private_achievements.pack(json.loads(Path(arguments[0]).read_text(encoding='utf-8'))))


if __name__ == '__main__':
    main(sys.argv[1:])
