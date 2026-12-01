"""Allows `python -m archguard <command> ...` as an alternative to the
installed `archguard` command."""

import sys

from archguard.cli import main

sys.exit(main())
