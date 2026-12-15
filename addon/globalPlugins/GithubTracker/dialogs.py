# dialogs.py

import wx
import gui
import ui
from logHandler import log
import addonHandler

addonHandler.initTranslation()

MAX_REPORT_CHARS = 30000


def _clip(text, limit):
    if len(text) <= limit:
        return text
    return text[:limit] + "\n" + _("...truncated")


class _ReportDialog(wx.Dialog):
    def __init__(self, parent, title, text):
        super().__init__(parent, title=title, size=(700, 480),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._finished = False
        panel = wx.Panel(self)
        mainSizer = wx.BoxSizer(wx.VERTICAL)
        self.textCtrl = wx.TextCtrl(panel, value=_clip(text, MAX_REPORT_CHARS),
                                    style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP)
        mainSizer.Add(self.textCtrl, 1, wx.ALL | wx.EXPAND, 10)
        btnSizer = wx.BoxSizer(wx.HORIZONTAL)
        copyBtn = wx.Button(panel, label=_("&Copy"))
        closeBtn = wx.Button(panel, label=_("Close"))
        copyBtn.Bind(wx.EVT_BUTTON, self._onCopy)
        closeBtn.Bind(wx.EVT_BUTTON, lambda evt: self._finish())
        btnSizer.Add(copyBtn, 0, wx.RIGHT, 10)
        btnSizer.Add(closeBtn, 0)
        mainSizer.Add(btnSizer, 0, wx.ALIGN_CENTER | wx.ALL, 10)
        panel.SetSizer(mainSizer)
        self.Bind(wx.EVT_CLOSE, lambda evt: self._finish())
        self.Bind(wx.EVT_CHAR_HOOK, self._onCharHook)
        self.CentreOnScreen()
        self.textCtrl.SetFocus()

    def _onCopy(self, event):
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(self.textCtrl.GetValue()))
            wx.TheClipboard.Close()
            ui.message(_("Copied"))

    def _onCharHook(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self._finish()
            return
        event.Skip()

    def _finish(self):
        if self._finished:
            return
        self._finished = True
        gui.mainFrame.postPopup()
        self.Destroy()


def _popup(dialogFactory):
    try:
        gui.mainFrame.prePopup()
        dlg = dialogFactory()
        dlg.Show()
        dlg.Raise()
    except RuntimeError as e:
        log.error(f"Could not show dialog: {e}")


def showReport(title, text):
    """Non-blocking scrollable report with a copy button; safe to call from any thread."""
    wx.CallAfter(_popup, lambda: _ReportDialog(gui.mainFrame, title, text))
