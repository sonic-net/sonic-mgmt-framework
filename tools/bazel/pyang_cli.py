"""Run the pyang CLI from the pinned pyang package."""

import sys

from pyang.scripts.pyang_tool import run

if __name__ == "__main__":
    sys.exit(run())
