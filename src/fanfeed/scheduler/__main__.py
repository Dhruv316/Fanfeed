"""`python -m fanfeed.scheduler <command>` (A09 part 3.2). The only command so far is `plan`."""

import sys

from fanfeed.scheduler.plan_command import main

if __name__ == "__main__":
    sys.exit(main())
