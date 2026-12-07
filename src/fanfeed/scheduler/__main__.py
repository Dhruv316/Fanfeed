"""`python -m fanfeed.scheduler <command>` (A09, A09a): the commands are `plan` and `run`.

`plan` is the read-only plan (A09). `run` is the runner (A09a). The `run` module is imported
only when `run` is asked for, so `plan` still loads no source code.
"""

import sys
from collections.abc import Sequence

from fanfeed.scheduler.plan_command import main as plan_main


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "run":
        from fanfeed.scheduler.run_command import main as run_main

        return run_main(args[1:])
    return plan_main(args)


if __name__ == "__main__":
    sys.exit(main())
