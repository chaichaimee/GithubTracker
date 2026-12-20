# addonCore.py

import ctypes

import addonHandler
import config
import core
import globalPluginHandler
import gui
import scriptHandler
from logHandler import log

from . import floatingMenu
from . import menuSpeech
from . import release_tracker

addonHandler.initTranslation()

# The single-tap action waits for the multi-press timeout of NVDA plus this margin.
TAP_MARGIN_MS = 60


def tapAction(repeatCount, menuIsOpen):
    """Decide what a press of the gesture does: menu, close or tracker."""
    if repeatCount >= 1:
        return "menu"
    if menuIsOpen:
        return "close"
    return "tracker"


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
    scriptCategory = _("GithubTracker")

    def __init__(self):
        super().__init__()
        self._singleTapTimer = None
        self._returnHwnd = 0
        try:
            menuSpeech.register()
        except Exception as error:
            log.error("GithubTracker: could not register the menu speech filter: %r" % (error,), exc_info=True)
        try:
            release_tracker.start()
        except Exception as error:
            log.error("GithubTracker: could not start the tracker: %r" % (error,), exc_info=True)

    def terminate(self):
        self._cancelSingleTap()
        try:
            floatingMenu.closeActive(restoreForeground=False)
            floatingMenu.cancelPending()
        except Exception as error:
            log.error("GithubTracker: could not close the menu: %r" % (error,), exc_info=True)
        try:
            menuSpeech.unregister()
        except Exception as error:
            log.error("GithubTracker: could not remove the menu speech filter: %r" % (error,), exc_info=True)
        try:
            release_tracker.stop()
        except Exception as error:
            log.error("GithubTracker: could not stop the tracker: %r" % (error,), exc_info=True)
        super().terminate()

    @scriptHandler.script(
        description=_("Release tracker: press once to open it, twice for the menu"),
        gesture="kb:alt+windows+g",
    )
    def script_githubTracker(self, gesture):
        action = tapAction(scriptHandler.getLastScriptRepeatCount(), floatingMenu.isActive())
        self._cancelSingleTap()
        if action == "close":
            floatingMenu.closeActive(restoreForeground=True)
            return
        if action == "menu":
            self._showMenu()
            return
        delayMs = config.conf["keyboard"]["multiPressTimeout"] + TAP_MARGIN_MS
        self._singleTapTimer = core.callLater(delayMs, self._openTracker)

    def _cancelSingleTap(self):
        timer = self._singleTapTimer
        self._singleTapTimer = None
        if timer is not None and timer.IsRunning():
            timer.Stop()

    def _openTracker(self):
        self._singleTapTimer = None
        release_tracker.showDialog(gui.mainFrame)

    def _menuEntries(self):
        return [
            (_("Release tracker..."), release_tracker.showReleases, None),
            (_("Favorite tracker..."), release_tracker.showFavorites, None),
            (_("Report today..."), release_tracker.showReport, None),
            (_("Check new releases now"), release_tracker.checkNow, _("Checking releases...")),
        ]

    def _showMenu(self):
        # The window to return to must be read before the menu takes the focus
        self._returnHwnd = ctypes.windll.user32.GetForegroundWindow()
        try:
            menuSpeech.arm()
            floatingMenu.showMenu("", self._menuEntries(), self._returnHwnd)
        except Exception as error:
            log.error("GithubTracker: could not open the menu: %r" % (error,), exc_info=True)
