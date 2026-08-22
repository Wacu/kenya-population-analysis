"""Present so pytest puts the repository root on sys.path.

This lets the tests import the package as `from src import config` regardless of
whether pytest is invoked as `pytest` or `python -m pytest`.
"""
