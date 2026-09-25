"""
run_all.py
----------
Entry point for CampusConnect.  Starts the supervisor (P0), which in turn
starts all child processes in the order specified in §11.2C.

Usage
-----
    python run_all.py

The if __name__ == "__main__": guard below is required on Windows, where
Python's 'spawn' start method re-imports every module when creating a child
process (§W6).  Without the guard, importing run_all.py inside a child
would call supervisor.main() recursively and fork-bomb the machine.
"""

from processcore import supervisor

if __name__ == "__main__":
    supervisor.main()
