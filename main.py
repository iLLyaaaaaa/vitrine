"""Vitrine entry point.

S0: only the overlay demo exists, so this just runs it. Single instance,
tray, hover state machine and settings arrive in S1 / S7.
"""
from vitrine.overlay import main

if __name__ == "__main__":
    raise SystemExit(main())
