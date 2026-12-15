# floatingMenu.py

import ctypes
import wx
import gui
import core
import ui
import addonHandler
from logHandler import log

from . import menuSpeech

addonHandler.initTranslation()

AUTO_CLOSE_MS = 20000
RESTORE_DELAY_MS = 50
HANDLER_DELAY_MS = 150
# The previous window can take the foreground back right after a dialog opens, so the check repeats
DIALOG_FRONT_DELAYS_MS = (200, 500, 1000)
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002

_user32 = ctypes.windll.user32
_activeMenu = None
_pendingRun = None


def _forceForegroundWindow(hwnd):
    if not hwnd or not _user32.IsWindow(hwnd):
        return False
    if _user32.GetForegroundWindow() == hwnd:
        return True
    # A bare Alt tap lifts Windows' focus-stealing restriction so SetForegroundWindow is honoured
    _user32.keybd_event(VK_MENU, 0, 0, 0)
    _user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    _user32.SetForegroundWindow(hwnd)
    return _user32.GetForegroundWindow() == hwnd


def _frontDialogIfBehind(dialog):
    try:
        if not dialog.IsShown():
            return
        hwnd = dialog.GetHandle()
    except RuntimeError:
        return
    if _user32.GetForegroundWindow() == hwnd:
        return
    log.debug("GithubTracker dialog was behind another window; bringing it to the front")
    _forceForegroundWindow(hwnd)


def raiseDialogToFront(dialog):
    for delayMs in DIALOG_FRONT_DELAYS_MS:
        core.callLater(delayMs, _frontDialogIfBehind, dialog)


def _runEntry(handler):
    global _pendingRun
    _pendingRun = None
    try:
        handler()
    except Exception as e:
        log.error(f"GithubTracker menu action failed: {e}", exc_info=True)


class _FloatingMenuFrame(wx.Frame):
    def __init__(self, title, entries, returnHwnd):
        style = wx.CAPTION | wx.CLOSE_BOX | wx.STAY_ON_TOP | wx.FRAME_NO_TASKBAR
        super().__init__(gui.mainFrame, title=title, style=style)
        self._entries = entries
        self._returnHwnd = returnHwnd
        self._closing = False
        self._restoreOnClose = False

        self._listBox = wx.ListBox(self, choices=[entry[0] for entry in entries], style=wx.LB_SINGLE)
        self._listBox.SetSelection(0)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self._listBox, 1, wx.ALL | wx.EXPAND, 8)
        self.SetSizer(sizer)
        self.SetClientSize((440, min(480, 26 * len(entries) + 40)))
        self.CentreOnScreen()

        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._onTimer, self._timer)
        self.Bind(wx.EVT_CHAR_HOOK, self._onCharHook)
        self.Bind(wx.EVT_ACTIVATE, self._onActivate)
        self.Bind(wx.EVT_CLOSE, self._onClose)
        self._listBox.Bind(wx.EVT_LISTBOX_DCLICK, self._onDoubleClick)

    def present(self):
        self.Show()
        self.Raise()
        if not _forceForegroundWindow(self.GetHandle()):
            log.debug("GithubTracker menu could not take the foreground")
        self._listBox.SetFocus()
        self._timer.Start(AUTO_CLOSE_MS, oneShot=True)

    def dismiss(self, restoreForeground):
        if self._closing:
            return
        self._restoreOnClose = restoreForeground
        self.Close()

    def _activateSelection(self):
        index = self._listBox.GetSelection()
        if index == wx.NOT_FOUND:
            return
        entry = self._entries[index]
        handler = entry[1]
        announce = entry[2] if len(entry) > 2 else None
        # Spoken before the menu closes so the focus speech of the previous window cannot come first
        if announce:
            ui.message(announce)
        self.dismiss(True)
        # Run outside NVDA's queue pump so a modal box cannot freeze speech and focus events
        global _pendingRun
        _pendingRun = wx.CallLater(HANDLER_DELAY_MS, _runEntry, handler)

    def _onCharHook(self, event):
        key = event.GetKeyCode()
        if key == wx.WXK_ESCAPE:
            self.dismiss(True)
            return
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self._activateSelection()
            return
        self._timer.Start(AUTO_CLOSE_MS, oneShot=True)
        if key in (wx.WXK_UP, wx.WXK_DOWN) and not event.HasModifiers():
            if self._wrapSelection(key == wx.WXK_UP):
                return
        event.Skip()

    def _wrapSelection(self, goingUp):
        count = self._listBox.GetCount()
        index = self._listBox.GetSelection()
        if count < 2 or index == wx.NOT_FOUND:
            return False
        if goingUp and index == 0:
            self._listBox.SetSelection(count - 1)
            return True
        if not goingUp and index == count - 1:
            self._listBox.SetSelection(0)
            return True
        return False

    def _onDoubleClick(self, event):
        self._activateSelection()

    def _onActivate(self, event):
        event.Skip()
        if not event.GetActive() and not self._closing:
            wx.CallAfter(self.dismiss, False)

    def _onTimer(self, event):
        self.dismiss(True)

    def _onClose(self, event):
        global _activeMenu
        self._closing = True
        self._timer.Stop()
        if _activeMenu is self:
            _activeMenu = None
        hwnd = self._returnHwnd
        restore = self._restoreOnClose
        self.Destroy()
        if restore and hwnd:
            core.callLater(RESTORE_DELAY_MS, _forceForegroundWindow, hwnd)


def cancelPending():
    global _pendingRun
    pending = _pendingRun
    _pendingRun = None
    if pending is not None and pending.IsRunning():
        pending.Stop()


def isActive():
    return _activeMenu is not None


def closeActive(restoreForeground=False):
    global _activeMenu
    frame = _activeMenu
    _activeMenu = None
    if frame is None:
        return
    try:
        frame.dismiss(restoreForeground)
    except RuntimeError:
        log.debug("GithubTracker menu was already destroyed")


def showMenu(title, entries, returnHwnd):
    global _activeMenu
    closeActive(False)
    if not entries:
        return
    frame = _FloatingMenuFrame(title, entries, returnHwnd)
    _activeMenu = frame
    frame.present()
