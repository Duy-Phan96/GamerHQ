"""Fail closed before a generic Docker rebuild could discard external Skills.

Consumes resolved Compose JSON privately through stdin. Never prints values.
The reviewed immutable-image update path is deliberately separate from this
guard. No Docker or database writes are performed.
"""
import json
import sys


def permits_generic_build(config):
    if not isinstance(config, dict):
        return False
    services = config.get("services")
    if not isinstance(services, dict) or not isinstance(services.get("gamerhq"), dict):
        return False
    env = services["gamerhq"].get("environment")
    if not isinstance(env, dict):
        return False
    value = env.get("GAMERHQ_EXTERNAL_SKILLS")
    return value is None or (isinstance(value, str) and not value.strip())


def main():
    try:
        allowed = permits_generic_build(json.load(sys.stdin))
    except (ValueError, TypeError, OSError):
        allowed = False
    if not allowed:
        print("Generic build blocked: reviewed external-Skill image required or Compose configuration unverified.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
