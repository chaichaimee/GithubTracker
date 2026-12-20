"""Screening and a time limit for regular expressions typed by the user (Section 5.17)."""

import re
import time

MAX_PATTERN_LENGTH = 200

# A group that repeats inside, such as (a+)+, (a*)* or (a{2,})+, can take exponential time to fail.
_NESTED_REPEAT = re.compile(r"\((?:[^()\\]|\\.)*(?:[*+]|\{\d*,\d*\})(?:[^()\\]|\\.)*\)\s*(?:[*+?]|\{\d*,?\d*\})")


# A quantified group of plain alternatives, such as (a|ab)* or (x|x)+
_QUANTIFIED_ALTERNATION = re.compile(r"\(\??:?([^()\\|]*(?:\|[^()\\|]*)+)\)\s*(?:[+*]|\{\d+,\d*\})")

# Several unbounded wildcards or repeats in one pattern, such as .*.*.*x or a*a*a*a*b, grow polynomially.
_UNBOUNDED_WILDCARD = re.compile(r"\.(?:[+*]|\{\d+,\d*\})")
_UNBOUNDED_REPEAT = re.compile(r"(?<!\\)(?:[+*]|\{\d+,\d*\})")
MAX_UNBOUNDED_WILDCARDS = 2
MAX_UNBOUNDED_REPEATS = 3


def _hasOverlappingAlternatives(pattern):
    for found in _QUANTIFIED_ALTERNATION.finditer(pattern):
        firstChars = [branch[:1] for branch in found.group(1).split("|")]
        if len(set(firstChars)) < len(firstChars) or "" in firstChars:
            return True
    return False


def isRiskyPattern(pattern):
    """True for a pattern that is too long or that can take exponential or high polynomial time to fail."""
    if len(pattern) > MAX_PATTERN_LENGTH:
        return True
    if _NESTED_REPEAT.search(pattern) is not None or _hasOverlappingAlternatives(pattern):
        return True
    if len(_UNBOUNDED_WILDCARD.findall(pattern)) > MAX_UNBOUNDED_WILDCARDS:
        return True
    return len(_UNBOUNDED_REPEAT.findall(pattern)) > MAX_UNBOUNDED_REPEATS


class TimeBudget:
    """A cumulative time limit for one pass over many texts."""

    def __init__(self, seconds):
        self._end = time.perf_counter() + seconds

    @property
    def exhausted(self):
        return time.perf_counter() > self._end
