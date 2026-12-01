"""A cache for the tests that is never carried from one mutant to another.

mutmut 3.6.0 runs the tests once to learn which reach which code, then forks that process for each mutant, so a cache
filled in that first run would come into each mutant's run already full: a test would then check the unmutated code's
result while the mutant goes unseen. It sets MUTANT_UNDER_TEST to the mutant's name in each, so a cache keyed by it
starts empty for each mutant. In an ordinary run MUTANT_UNDER_TEST is not set, and this is a plain cache.
"""
import functools
import os


def cache(function):
    """`function`, its results kept for each set of arguments while one mutant, or none, is under test."""
    @functools.lru_cache(maxsize=None)
    def kept(mutant, *args):
        return function(*args)

    @functools.wraps(function)
    def call(*args):
        return kept(os.environ.get("MUTANT_UNDER_TEST"), *args)
    call.cache_clear = kept.cache_clear
    return call
