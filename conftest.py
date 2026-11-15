"""Package-root pytest configuration for the reviewer reproducibility package.

The delivered package is immutable; running the delivered
tests must not add bytecode caches or pytest caches inside it.  This conftest
disables bytecode writing for every module imported after it loads, and
``pytest.ini`` disables the cache provider.
"""
import sys

sys.dont_write_bytecode = True
