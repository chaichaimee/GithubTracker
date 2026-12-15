# menuSpeech.py

import time

import controlTypes
from logHandler import log

try:
    from speech.extensions import filter_speechSequence
except ImportError:
    filter_speechSequence = None

ARM_SECONDS = 1.5
_ROLE_NAMES = ("PANE", "LIST", "WINDOW", "FRAME", "DIALOG")

_armedUntil = 0.0
_registered = False


def _roleLabels():
    labels = set()
    for name in _ROLE_NAMES:
        role = getattr(controlTypes.Role, name, None)
        if role is not None:
            labels.add(role.displayString)
    return labels


def _filter(speechSequence):
    global _armedUntil
    if time.monotonic() > _armedUntil:
        return speechSequence
    labels = _roleLabels()
    kept = []
    for item in speechSequence:
        if isinstance(item, str) and item.strip() in labels:
            continue
        if isinstance(item, str) and item.strip():
            # The first real text, the first menu item, ends the quiet window
            _armedUntil = 0.0
        kept.append(item)
    return kept


def arm():
    """Drop the pane and list role words for the menu that is about to take focus."""
    global _armedUntil
    _armedUntil = time.monotonic() + ARM_SECONDS


def register():
    global _registered
    if filter_speechSequence is None or _registered:
        return
    filter_speechSequence.register(_filter)
    _registered = True


def unregister():
    global _registered, _armedUntil
    _armedUntil = 0.0
    if filter_speechSequence is None or not _registered:
        return
    try:
        filter_speechSequence.unregister(_filter)
    except (KeyError, ValueError) as error:
        log.error("GithubTracker: could not remove the menu speech filter: %r" % (error,))
    _registered = False
