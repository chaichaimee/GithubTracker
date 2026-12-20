# release_download.py

import ctypes
import hashlib
import http.client
import os
import re
import shutil
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
import winreg
from ctypes import wintypes

import addonHandler
import core
import globalVars
import tones
import ui
import wx
from logHandler import log

addonHandler.initTranslation()

USER_AGENT = "NVDA-GithubTracker"
ASSET_HOST = "github.com"
ADDON_EXTENSION = ".nvda-addon"
ARCHIVE_EXTENSION = ".zip"
# GitHub accepts at most 2 GiB per release file, so this only stops a runaway stream.
MAX_DOWNLOAD_BYTES = 2 * 1024 * 1024 * 1024
READ_CHUNK_BYTES = 64 * 1024
REQUEST_TIMEOUT_SECONDS = 30
MAX_SPOKEN_LENGTH = 80
# Gives the focus announcement after the context menu closes time to finish before the start message.
START_MESSAGE_DELAY_MS = 500
DONE_BEEP_HZ = 880
DONE_BEEP_MS = 150
# Windows known folder id of the per-user Downloads folder.
FOLDERID_DOWNLOADS = "{374DE290-123F-4565-9164-39C4925E467B}"
_INVALID_FILE_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_stopRequested = threading.Event()
_activeWorker = None
_startMessageTimer = None


class _DownloadError(Exception):
    pass


def prepare():
    _stopRequested.clear()


def stop():
    global _activeWorker, _startMessageTimer
    _stopRequested.set()
    _activeWorker = None
    if _startMessageTimer is not None:
        _startMessageTimer.Stop()
        _startMessageTimer = None


def formatSize(sizeBytes):
    """Returns a short size such as 300 KB or 1.56 MB (1024-based, as Windows shows file sizes)."""
    if sizeBytes < 1024:
        return "%d B" % sizeBytes
    if sizeBytes < 1024 * 1024:
        return "%d KB" % round(sizeBytes / 1024)
    if sizeBytes < 1024 * 1024 * 1024:
        return "%.2f MB" % (sizeBytes / (1024 * 1024))
    return "%.2f GB" % (sizeBytes / (1024 * 1024 * 1024))


def isWantedFile(name):
    """Add-on packages and zip archives are offered for download."""
    return name.lower().endswith((ADDON_EXTENSION, ARCHIVE_EXTENSION))


def parseDigest(value):
    """The lower-case SHA-256 of a GitHub digest such as sha256:<hex>, or an empty text when there is none."""
    if not isinstance(value, str):
        return ""
    text = value.strip().lower()
    if text.startswith("sha256:"):
        text = text[len("sha256:"):]
    return text if _SHA256_RE.match(text) else ""


def isAssetUrl(url):
    parts = urllib.parse.urlparse(url or "")
    return parts.scheme == "https" and parts.netloc == ASSET_HOST


def getSystemDownloadsFolder():
    """Returns the Windows Downloads folder, the default of browsers; empty when Windows cannot say."""
    folderId = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(FOLDERID_DOWNLOADS).bytes_le)
    pathPointer = ctypes.c_wchar_p()
    folder = ""
    try:
        getKnownFolderPath = ctypes.windll.shell32.SHGetKnownFolderPath
        getKnownFolderPath.argtypes = [
            ctypes.c_void_p,
            wintypes.DWORD,
            wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_wchar_p),
        ]
        getKnownFolderPath.restype = ctypes.c_long
        result = getKnownFolderPath(ctypes.byref(folderId), 0, None, ctypes.byref(pathPointer))
        if result == 0:
            folder = pathPointer.value or ""
        if pathPointer:
            ctypes.windll.ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
            ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(pathPointer, ctypes.c_void_p))
    except (AttributeError, OSError) as error:
        log.warning("GithubTracker download: could not ask Windows for the Downloads folder: %r" % (error,))
    return folder


def _registryDownloadsFolder():
    """The Downloads folder as Windows stores it for the current user; empty when it is not there."""
    keyPath = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, keyPath, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            value, kind = winreg.QueryValueEx(key, FOLDERID_DOWNLOADS)
    except OSError:
        return ""
    if not isinstance(value, str):
        return ""
    return _expandVariables(value) if kind == winreg.REG_EXPAND_SZ else value


def _expandVariables(text):
    """Replace %NAME% in a Windows path with the value of the variable."""
    try:
        size = ctypes.windll.kernel32.ExpandEnvironmentStringsW(text, None, 0)
        if size <= 0:
            return text
        buffer = ctypes.create_unicode_buffer(size)
        ctypes.windll.kernel32.ExpandEnvironmentStringsW(text, buffer, size)
    except (AttributeError, OSError) as error:
        log.warning("GithubTracker download: could not expand %s: %r" % (text, error))
        return ""
    return buffer.value


def _ownDownloadsFolder():
    """The last resort, as in addonStoreLite: a folder of the add-on, for when Windows names no Downloads folder."""
    return os.path.join(globalVars.appArgs.configPath, "ChaiChaimee", "GithubTracker", "downloads")


def getDownloadFolder(chosen=""):
    """The folder the user chose, else the Downloads folder of Windows (where browsers save), else a folder of the add-on."""
    if chosen and os.path.isabs(chosen):
        return chosen
    return getSystemDownloadsFolder() or _registryDownloadsFolder() or _ownDownloadsFolder()


def _shorten(text):
    if len(text) <= MAX_SPOKEN_LENGTH:
        return text
    return text[:MAX_SPOKEN_LENGTH] + _("... shortened")


def _fileNameOf(asset):
    name = _INVALID_FILE_NAME_CHARS.sub("_", str(asset.get("name") or "")).strip(" .")
    if not name:
        name = "addon" + ADDON_EXTENSION
    return name


def beginDownload(label, asset, folder=""):
    """Save the file of an asset (a dictionary with name, url and size) to the chosen folder in the background."""
    global _activeWorker, _startMessageTimer
    url = asset.get("url", "") if isinstance(asset, dict) else ""
    if not isAssetUrl(url):
        ui.message(_("No download address"))
        return
    if _activeWorker is not None and _activeWorker.is_alive():
        ui.message(_("A download is already in progress"))
        return
    folderPath = getDownloadFolder(folder)
    if not folderPath or not os.path.isabs(folderPath):
        ui.message(_("Set a download folder"))
        return
    targetPath = os.path.join(folderPath, _fileNameOf(asset))
    startMessage = _("Downloading {name}").format(name=_shorten(label or os.path.basename(targetPath)))
    _startMessageTimer = core.callLater(START_MESSAGE_DELAY_MS, ui.message, startMessage)
    worker = threading.Thread(
        target=_downloadFile,
        args=(url, targetPath, parseDigest(asset.get("sha256"))),
        name="GithubTrackerDownload",
        daemon=True,
    )
    _activeWorker = worker
    worker.start()


def _checkFreeSpace(folder, needed):
    """Refuse a download that cannot fit in the folder's drive; needed is the size the server declares."""
    if needed <= 0:
        return
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return
    if needed > free:
        raise _DownloadError(_("Download failed: not enough disk space"))


def _fetchToFile(url, partPath, expectedSha256=""):
    received = 0
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        declaredLength = int(response.headers.get("Content-Length") or 0)
        if declaredLength > MAX_DOWNLOAD_BYTES:
            raise _DownloadError(_("Download failed: the file is too large"))
        _checkFreeSpace(os.path.dirname(partPath), declaredLength)
        with open(partPath, "wb") as partFile:
            while True:
                if _stopRequested.is_set():
                    raise _DownloadError("stopped")
                chunk = response.read(READ_CHUNK_BYTES)
                if not chunk:
                    break
                received += len(chunk)
                if received > MAX_DOWNLOAD_BYTES:
                    raise _DownloadError(_("Download failed: the file is too large"))
                digest.update(chunk)
                partFile.write(chunk)
            partFile.flush()
            os.fsync(partFile.fileno())
    if not received:
        raise _DownloadError(_("Download failed: the file was empty"))
    if expectedSha256 and digest.hexdigest() != expectedSha256:
        raise _DownloadError(_("Download failed: the file does not match its checksum"))


def _removeIfPresent(path):
    try:
        if os.path.isfile(path):
            os.unlink(path)
    except OSError as error:
        log.warning("GithubTracker download: could not remove %s: %r" % (path, error))


def _downloadFile(url, targetPath, expectedSha256=""):
    partPath = targetPath + ".part"
    resultMessage = ""
    try:
        os.makedirs(os.path.dirname(targetPath), exist_ok=True)
        _fetchToFile(url, partPath, expectedSha256)
        os.replace(partPath, targetPath)
        log.info("GithubTracker download: download completed")
    except _DownloadError as error:
        log.warning("GithubTracker download: download rejected: %s" % (error,))
        resultMessage = str(error)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as error:
        log.warning("GithubTracker download: download failed: %r" % (error,))
        resultMessage = _("Download failed")
    finally:
        _removeIfPresent(partPath)
    if _stopRequested.is_set():
        return
    wx.CallAfter(_announceResult, resultMessage)


def _announceResult(message):
    """Runs on the main thread. The pending "Downloading" message is dropped first, so it is never spoken after the result."""
    global _startMessageTimer
    if _startMessageTimer is not None:
        _startMessageTimer.Stop()
        _startMessageTimer = None
    if message:
        ui.message(message)
    else:
        tones.beep(DONE_BEEP_HZ, DONE_BEEP_MS)
