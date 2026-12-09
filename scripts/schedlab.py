"""Dev harness: talk to the Homey Schedules and Logic API directly, without restarting Claude.

    uv run python scripts/schedlab.py state                 # GET /schedules/state
    uv run python scripts/schedlab.py list                  # dump -> ref/schedules/
    uv run python scripts/schedlab.py targets               # dump -> ref/scheduletargets/
    uv run python scripts/schedlab.py get <id>
    uv run python scripts/schedlab.py create <file.json>    # body: the schedule object itself
    uv run python scripts/schedlab.py update <id> <file.json>
    uv run python scripts/schedlab.py delete <id>
    uv run python scripts/schedlab.py time [get|set <ISO>|unset]   # debug clock: affects the WHOLE house
    uv run python scripts/schedlab.py log                   # GET /debug/log
    uv run python scripts/schedlab.py vars                  # dump logic variables -> ref/variables/
"""

import json
import sys

from flowlab import REF, call, client, save

SCHED = "/api/manager/schedules"
LOGIC = "/api/manager/logic"


def dump(items: dict, folder: str) -> None:
    for old in (REF / folder).glob("*.json"):  # a deleted schedule must not linger in the dump
        old.unlink()
    for item in items.values():
        save(REF / folder / f"{item['id']}.json", item)
    print(f"{len(items)} -> {REF / folder}")


def main(argv: list[str]) -> None:
    if not argv:
        sys.exit(__doc__)
    cmd, args = argv[0], argv[1:]
    with client() as h:
        if cmd == "state":
            print(json.dumps(call(h, "GET", f"{SCHED}/state"), indent=2))
        elif cmd == "list":
            dump(call(h, "GET", f"{SCHED}/schedule"), "schedules")
        elif cmd == "targets":
            dump(call(h, "GET", f"{SCHED}/scheduletarget"), "scheduletargets")
        elif cmd == "vars":
            dump(call(h, "GET", f"{LOGIC}/variable"), "variables")
        elif cmd == "get":
            print(json.dumps(call(h, "GET", f"{SCHED}/schedule/{args[0]}"), indent=2))
        elif cmd == "create":
            body = json.loads(open(args[0]).read())
            print(json.dumps(call(h, "POST", f"{SCHED}/schedule", body), indent=2))
        elif cmd == "update":
            body = json.loads(open(args[1]).read())
            print(json.dumps(call(h, "PUT", f"{SCHED}/schedule/{args[0]}", body), indent=2))
        elif cmd == "delete":
            call(h, "DELETE", f"{SCHED}/schedule/{args[0]}")
            print("deleted", args[0])
        elif cmd == "time":
            sub = args[0] if args else "get"
            if sub == "set":
                call(h, "PUT", f"{SCHED}/debug/time", {"dateTime": args[1]})
            elif sub == "unset":
                call(h, "DELETE", f"{SCHED}/debug/time")
            print(json.dumps(call(h, "GET", f"{SCHED}/debug/time"), indent=2))
        elif cmd == "log":
            print(json.dumps(call(h, "GET", f"{SCHED}/debug/log"), indent=2))
        else:
            sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
