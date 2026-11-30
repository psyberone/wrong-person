"""python -m wrong_person: the command, as cli.main runs it. Imported, it starts nothing."""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
