# release_tracker.py

import ctypes
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

import addonHandler
import api
import globalVars
import gui
import tones
import ui
import wx
from logHandler import log

from . import dialogs
from . import floatingMenu
from . import regexGuard
from . import release_download

addonHandler.initTranslation()

API_ROOT = "https://api.github.com"
USER_AGENT = "NVDA-GithubTracker"
PER_PAGE = 100
MAX_RELEASE_PAGES = 3
TIMEOUT = 15
# A reply larger than this is refused (a page of 100 releases with long notes stays far below it).
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
# Repositories and developers are asked about this many at a time.
MAX_CONCURRENT_FETCHES = 4
STARTUP_DELAY = 45
RATE_WAIT_DEFAULT = 900
RATE_WAIT_MIN = 60
STORE_VERSION = 6
# Stored data older than this lacks the download files, their checksums or the longer release list, so every repository is fetched again once.
ETAG_RESET_BELOW = 6
ASSETS_KEPT = 12
ADDON_NAME = "GithubTracker"
SETTINGS_FILE = ADDON_NAME + "_settings.json"
HISTORY_FILE = ADDON_NAME + "_history.json"
HISTORY_FILE_VERSION = 1
DEVELOPERS_FOLDER = "Developers"
# Where this data was kept before the add-on had its own home.
PREVIOUS_HOME = "ChaiBot"
PREVIOUS_SETTINGS_FILE = "release_tracker.json"
DEVELOPER_FILE_VERSION = 1
# Times that change on every check; a developer file is rewritten for them only when the add-on closes.
VOLATILE_FIELDS = ("fetched", "next")
# A background check asks a quiet repository less often; Check now always asks every repository.
ACTIVE_DAYS = 30
RECENT_DAYS = 180
RECENT_RECHECK_SECONDS = 6 * 3600
DORMANT_RECHECK_SECONDS = 24 * 3600
TITLE_MAX = 60
RECENT_KEPT = 10
NOTES_KEPT = 700
UNSEEN_KEPT = 200
HISTORY_KEPT = 50
# The new label of a notification shows this long after a dialog first listed it.
NEW_LIFESPAN = 24 * 60 * 60
# Name of the first row of the Developers list, which lists every repository (a GitHub owner cannot be named so).
ALL_OWNER = "*all*"
# Name of the second row, which lists only the repositories that carry the new label.
NEW_OWNER = "*new*"
# Developer groups offered on first use; the user can add, rename and delete them.
DEFAULT_GROUPS = ("NVDA add-ons", "Apps", "Libraries")
GROUP_NAME_MAX = 40
# The values of the Group box that are not a group name; a group name cannot hold an asterisk.
ALL_GROUPS = ""
NO_GROUP = "*none*"
# Messages of a Windows list box: selection, Shift anchor and focused item of a multiple selection
LB_SETSEL = 0x0185
LB_SETANCHORINDEX = 0x019C
LB_SETCARETINDEX = 0x019E
LB_GETCARETINDEX = 0x019F
FIND_DEBOUNCE_MS = 300
# The count of selected developers is spoken after NVDA has read the focused row.
SELECTION_SPEECH_MS = 250
# One pass over the developers stops after this long (the watchdog frees NVDA after a few seconds).
FIND_BUDGET_SECONDS = 0.25
FIND_TEXT_MAX = 120
# A regular expression runs on a worker thread; its answer is waited for this long.
FIND_WORKER_TIMEOUT_MS = 1500
# The two pages of the tracker dialog; the last one shown is remembered.
VIEWS = ("release", "favorite")
# How the repository list names entries where owners are mixed: owner/name or the name alone.
REPO_FORMATS = ("full", "short")
# A query counts as a regular expression when it has anchors, groups, sets, alternatives, escapes or .* style repeats.
_REGEX_HINT = re.compile(r"[\^$|\[\](){}\\]|\.[*+?]")
PROGRESS_INTERVAL = 1.5
INTERVAL_MINUTES = (0, 15, 30, 60, 120, 240, 720, 1440, 10080)
DEFAULT_INTERVAL = 60
ALERT_MODES = ("speech", "beep", "off")

_OWNER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,38}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/([^/\s?#]+)(?:/([^/\s?#]+))?",
    re.IGNORECASE,
)
# Device names that Windows does not accept as a file name
_RESERVED_NAMES = frozenset(
    ["con", "prn", "aux", "nul"] + ["com%d" % number for number in range(10)] + ["lpt%d" % number for number in range(10)]
)
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,255}$")
_NEXT_RE = re.compile(r'<([^>]+)>\s*;\s*rel="next"')

_tracker = None
_dialog = None
_reportDialog = None


def repoKey(name):
    return name.lower()


def isDeveloper(target):
    return "/" not in target


def ownerOf(target):
    return target.split("/", 1)[0]


def shortName(name):
    """The repository part of owner/name, the way the list shows it."""
    return name.split("/", 1)[-1]


def parseTarget(text):
    """Return "owner/name" for a repository, "owner" for a developer, or None when the text is neither."""
    text = (text or "").strip()
    match = _URL_RE.match(text)
    if match:
        owner, name = match.group(1), match.group(2)
    else:
        parts = text.strip("/").split("/")
        if len(parts) > 2 or not parts[0]:
            return None
        owner = parts[0]
        name = parts[1] if len(parts) == 2 else None
    if name and name.lower().endswith(".git"):
        name = name[:-4]
    if not _OWNER_RE.match(owner):
        return None
    if name is None:
        return owner
    if not _NAME_RE.match(name) or name in (".", ".."):
        return None
    return "%s/%s" % (owner, name)


def intervalLabel(minutes):
    if minutes == 0:
        return _("Off")
    if minutes < 60:
        return _("{minutes} minutes").format(minutes=minutes)
    if minutes > 1440 and minutes % 1440 == 0:
        return _("{days} days").format(days=minutes // 1440)
    hours = minutes // 60
    if hours == 1:
        return _("1 hour")
    return _("{hours} hours").format(hours=hours)


def alertLabel(mode):
    if mode == "beep":
        return _("Beep")
    if mode == "off":
        return _("Off")
    return _("Speech")


def errorText(kind, detail):
    if kind == "notFound":
        return _("not found")
    if kind == "network":
        return _("network error")
    if kind == "rateLimited":
        return _("rate limit")
    if kind == "badData":
        return _("bad data")
    return _("HTTP {code}").format(code=detail)


_accessToken = ""


def setAccessToken(token):
    global _accessToken
    _accessToken = token or ""


def isValidToken(token):
    return bool(_TOKEN_RE.match(token))


def _authToken():
    return _accessToken


def _toFloat(value):
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        return 0.0


def developerFileName(owner):
    """File name of a developer in the Developers folder; a name Windows reserves gets an underscore in front."""
    name = owner.lower()
    if name in _RESERVED_NAMES:
        name = "_" + name
    return name + ".json"


def _renameDeveloperFiles(folder):
    """Give files named GithubTracker_<developer>.json their short name. A second run does nothing."""
    prefix = ADDON_NAME + "_"
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return
    for name in names:
        owner, extension = os.path.splitext(name[len(prefix):])
        if not name.startswith(prefix) or extension.lower() != ".json" or not _OWNER_RE.match(owner):
            continue
        source = os.path.join(folder, name)
        target = os.path.join(folder, developerFileName(owner))
        try:
            if not os.path.exists(target):
                os.replace(source, target)
            else:
                # Both names exist: the newer file wins and the other one is kept as a copy
                if os.path.getmtime(source) > os.path.getmtime(target):
                    os.replace(target, source + ".bak")
                    os.replace(source, target)
                else:
                    os.replace(source, source + ".bak")
        except OSError as error:
            log.warning("GithubTracker: could not rename %s: %r" % (name, error))


def _publishedAgeDays(published, now):
    """Whole days since a release date written YYYY-MM-DD, or None when the text is not a date."""
    try:
        stamp = time.mktime(time.strptime(published, "%Y-%m-%d"))
    except (TypeError, ValueError, OverflowError):
        return None
    return max(int((now - stamp) // 86400), 0)


def recheckDelay(latest, changed, now):
    """Seconds before a background check asks this repository again."""
    if changed:
        return 0
    if latest is None:
        return DORMANT_RECHECK_SECONDS
    age = _publishedAgeDays(latest["published"], now)
    if age is None or age <= ACTIVE_DAYS:
        return 0
    if age <= RECENT_DAYS:
        return RECENT_RECHECK_SECONDS
    return DORMANT_RECHECK_SECONDS


def _toInt(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class FetchResult:
    """status: ok, notModified, rateLimited or error. errorKind: notFound, network, badData, http or rateLimited."""

    def __init__(self):
        self.status = "error"
        self.items = []
        self.etag = None
        self.errorKind = None
        self.detail = ""
        self.rateRemaining = None
        self.rateReset = None
        self.retryAfter = None
        self.truncated = False


def _readRate(result, headers):
    if headers is None:
        return
    result.rateRemaining = _toInt(headers.get("X-RateLimit-Remaining"))
    result.rateReset = _toInt(headers.get("X-RateLimit-Reset"))
    result.retryAfter = _toInt(headers.get("Retry-After"))


def _nextLink(linkHeader):
    if not linkHeader:
        return None
    match = _NEXT_RE.search(linkHeader)
    if not match:
        return None
    url = match.group(1)
    # The token is only ever sent to the GitHub API itself.
    return url if url.startswith(API_ROOT + "/") else None


def _failHttp(result, error):
    code = error.code
    _readRate(result, error.headers)
    if code == 304:
        result.status = "notModified"
        return
    limited = code == 429 or (code == 403 and (result.rateRemaining == 0 or result.retryAfter is not None))
    if limited:
        result.status = "rateLimited"
        result.errorKind = "rateLimited"
    elif code == 404:
        result.errorKind = "notFound"
    else:
        result.errorKind = "http"
    result.detail = str(code)


def _get(url, etag, result):
    """One GitHub API request. Returns the parsed JSON and the response headers, or (None, None) with result filled."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = _authToken()
    if token:
        headers["Authorization"] = "Bearer " + token
    if etag:
        headers["If-None-Match"] = etag
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            responseHeaders = response.headers
    except urllib.error.HTTPError as error:
        try:
            _failHttp(result, error)
        finally:
            error.close()
        return None, None
    except (urllib.error.URLError, OSError, ValueError) as error:
        result.errorKind = "network"
        result.detail = str(getattr(error, "reason", error))
        return None, None
    _readRate(result, responseHeaders)
    if len(raw) > MAX_RESPONSE_BYTES:
        result.errorKind = "badData"
        result.detail = "too large"
        return None, None
    try:
        return json.loads(raw.decode("utf-8")), responseHeaders
    except (ValueError, UnicodeDecodeError):
        result.errorKind = "badData"
        return None, None


def _fetchList(firstUrl, etag, simplify, maxPages):
    result = FetchResult()
    url = firstUrl
    pages = 0
    firstEtag = None
    while url:
        data, responseHeaders = _get(url, etag if pages == 0 else None, result)
        if responseHeaders is None:
            return result
        if not isinstance(data, list):
            result.errorKind = "badData"
            return result
        if pages == 0:
            firstEtag = responseHeaders.get("ETag")
        for item in data:
            simple = simplify(item)
            if simple is not None:
                result.items.append(simple)
        pages += 1
        url = _nextLink(responseHeaders.get("Link"))
        if url and pages >= maxPages:
            result.truncated = True
            break
    result.status = "ok"
    # An ETag covers the first page only, so it is kept only when there was one page.
    result.etag = firstEtag if (pages == 1 and not result.truncated) else None
    return result


def fetchRepoInfo(name):
    """Ask GitHub about one repository. On success, items holds one dictionary with fork."""
    result = FetchResult()
    data, responseHeaders = _get("%s/repos/%s" % (API_ROOT, name), None, result)
    if responseHeaders is None:
        return result
    if not isinstance(data, dict):
        result.errorKind = "badData"
        return result
    result.status = "ok"
    result.items = [{"fork": bool(data.get("fork"))}]
    return result


def _pickAssets(item):
    """The downloadable files of a release (.nvda-addon first, then .zip): name, address and size."""
    assets = item.get("assets")
    if not isinstance(assets, list):
        return []
    picked = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = asset.get("name")
        url = asset.get("browser_download_url")
        if not isinstance(name, str) or not isinstance(url, str):
            continue
        if release_download.isWantedFile(name) and release_download.isAssetUrl(url):
            picked.append({
                "name": name, "url": url, "size": max(_toInt(asset.get("size")) or 0, 0),
                "sha256": release_download.parseDigest(asset.get("digest")),
            })
    picked.sort(key=lambda entry: (not entry["name"].lower().endswith(release_download.ADDON_EXTENSION), entry["name"].lower()))
    return picked[:ASSETS_KEPT]


def _simplifyRelease(item):
    if not isinstance(item, dict) or item.get("draft"):
        return None
    try:
        releaseId = int(item["id"])
    except (KeyError, TypeError, ValueError):
        return None
    return {
        "id": releaseId,
        "tag": str(item.get("tag_name") or item.get("name") or releaseId),
        "published": str(item.get("published_at") or "")[:10],
        "prerelease": bool(item.get("prerelease")),
        "url": str(item.get("html_url") or ""),
        "notes": str(item.get("body") or "")[:NOTES_KEPT],
        "assets": _pickAssets(item),
    }


def _simplifyRepo(item):
    if not isinstance(item, dict) or item.get("fork") or item.get("archived"):
        return None
    name = item.get("full_name")
    if not isinstance(name, str) or not parseTarget(name):
        return None
    return name


def fetchReleases(repo, etag=None):
    url = "%s/repos/%s/releases?per_page=%d" % (API_ROOT, repo, PER_PAGE)
    return _fetchList(url, etag, _simplifyRelease, MAX_RELEASE_PAGES)


def fetchDeveloperRepos(developer, etag=None):
    url = "%s/users/%s/repos?per_page=%d&type=owner&sort=pushed" % (API_ROOT, developer, PER_PAGE)
    return _fetchList(url, etag, _simplifyRepo, 1)


def sourceZip(repo, tag):
    """The Source code (zip) GitHub builds for a tag; it is not an uploaded file, so its name and address are made here."""
    if not tag:
        return None
    url = "https://github.com/%s/archive/refs/tags/%s.zip" % (repo, urllib.parse.quote(tag, safe="/"))
    return {"name": "%s-%s.zip" % (shortName(repo), tag), "url": url, "size": 0}


def latestOf(releases):
    """The newest release that is not a pre-release; if there is none, the newest release."""
    for release in releases:
        if not release["prerelease"]:
            return release
    return releases[0] if releases else None


def _cleanRelease(item):
    if not isinstance(item, dict):
        return None
    try:
        return {
            "id": int(item["id"]),
            "tag": str(item.get("tag", "")),
            "published": str(item.get("published", "")),
            "prerelease": bool(item.get("prerelease", False)),
            "url": str(item.get("url", "")),
            "notes": str(item.get("notes", "")),
            "assets": _cleanAssets(item.get("assets"), item.get("asset")),
        }
    except (KeyError, TypeError, ValueError):
        return None


def _cleanAssets(assets, single):
    """Stored files of a release; the older layout kept one file under "asset"."""
    items = assets if isinstance(assets, list) else ([single] if single else [])
    cleaned = []
    for asset in items:
        if not isinstance(asset, dict):
            continue
        name = asset.get("name")
        url = asset.get("url")
        if isinstance(name, str) and isinstance(url, str) and release_download.isAssetUrl(url):
            cleaned.append({
                "name": name, "url": url, "size": max(_toInt(asset.get("size")) or 0, 0),
                "sha256": release_download.parseDigest(asset.get("sha256")),
            })
    return cleaned[:ASSETS_KEPT]


def _cleanTitles(titles):
    cleaned = {}
    for key, title in titles.items():
        if isinstance(key, str) and isinstance(title, str) and title.strip():
            cleaned[key] = title.strip()[:TITLE_MAX]
    return cleaned


def _cleanData(data):
    """Stored repository entries with every field present; damaged entries are left out."""
    cleaned = {}
    for key, entry in data.items():
        if not isinstance(entry, dict):
            continue
        ids = entry.get("ids")
        if ids is not None and not isinstance(ids, list):
            continue
        recent = [_cleanRelease(item) for item in entry.get("recent", []) if isinstance(entry.get("recent"), list)]
        cleaned[str(key)] = {
            "etag": entry.get("etag") if isinstance(entry.get("etag"), str) else None,
            "fetched": entry.get("fetched", 0),
            "ids": ids,
            "recent": [item for item in recent if item is not None],
            "error": _cleanError(entry.get("error")),
            "checked": bool(entry.get("checked", False)),
            "next": _toFloat(entry.get("next")),
        }
    return cleaned


def _cleanError(error):
    if not isinstance(error, dict):
        return None
    return {"kind": str(error.get("kind", "http")), "detail": str(error.get("detail", ""))}


def _cleanDevelopers(developers):
    cleaned = {}
    for key, entry in developers.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("names"), list):
            continue
        cleaned[str(key)] = {
            "etag": entry.get("etag") if isinstance(entry.get("etag"), str) else None,
            "names": [str(name) for name in entry["names"] if parseTarget(str(name))],
            "fetched": entry.get("fetched", 0),
            "error": _cleanError(entry.get("error")),
            "known": bool(entry.get("known", True)),
        }
    return cleaned


def _cleanUnseen(unseen, now):
    cleaned = []
    for item in unseen:
        if not isinstance(item, dict) or not isinstance(item.get("repo"), str):
            continue
        cleaned.append({
            "repo": item["repo"], "id": _toInt(item.get("id")) or 0, "tag": str(item.get("tag", "")),
            "prerelease": bool(item.get("prerelease", False)), "url": str(item.get("url", "")),
            "kind": "repo" if item.get("kind") == "repo" else "release",
            "time": _toFloat(item.get("time")) or now, "shown": _toFloat(item.get("shown")),
        })
    return cleaned


def _cleanHistory(items):
    """Stored release notifications, oldest first, at most HISTORY_KEPT; damaged entries are left out."""
    cleaned = []
    seen = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("repo"), str):
            continue
        target = parseTarget(item["repo"])
        releaseId = _toInt(item.get("id"))
        if target is None or isDeveloper(target) or target != item["repo"] or releaseId is None:
            continue
        key = (repoKey(target), releaseId)
        if key in seen:
            continue
        seen.add(key)
        stamp = _toFloat(item.get("time"))
        try:
            time.localtime(stamp)
        except (OverflowError, OSError, ValueError):
            stamp = 0.0
        cleaned.append({
            "repo": target, "id": releaseId, "tag": str(item.get("tag", "")),
            "prerelease": bool(item.get("prerelease", False)), "url": str(item.get("url", "")),
            "published": str(item.get("published", "")), "notes": str(item.get("notes", ""))[:NOTES_KEPT],
            "assets": _cleanAssets(item.get("assets"), None), "time": stamp,
        })
    cleaned.sort(key=lambda entry: entry["time"])
    return cleaned[-HISTORY_KEPT:]


def _cleanFavorites(items):
    """The starred repositories, without repeats; anything that is not an owner/name pair is left out."""
    cleaned = []
    seen = set()
    if not isinstance(items, list):
        return cleaned
    for item in items:
        if not isinstance(item, str) or parseTarget(item) != item or isDeveloper(item):
            continue
        if repoKey(item) not in seen:
            seen.add(repoKey(item))
            cleaned.append(item)
    return cleaned


def _cleanMuted(items):
    """The mute choices as {lower-case name: True or False}; a name is a developer or an owner/name pair."""
    cleaned = {}
    if not isinstance(items, dict):
        return cleaned
    for name, value in items.items():
        if isinstance(name, str) and isinstance(value, bool) and parseTarget(name) == name:
            cleaned[repoKey(name)] = value
    return cleaned


def cleanGroupName(name):
    """A group name as it is stored: single spaces, no asterisk, at most GROUP_NAME_MAX characters."""
    if not isinstance(name, str):
        return ""
    return " ".join(name.replace("*", " ").split())[:GROUP_NAME_MAX].rstrip()


def _cleanGroupNames(names):
    if not isinstance(names, list):
        return list(DEFAULT_GROUPS)
    cleaned = []
    seen = set()
    for name in map(cleanGroupName, names):
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            cleaned.append(name)
    return cleaned


def _cleanGroupOf(items, names):
    if not isinstance(items, dict):
        return {}
    return {repoKey(owner): name for owner, name in items.items() if isinstance(owner, str) and name in names}


class Row:
    """kind: developer (the title of an owner group) or repo. target is the tracked entry that removing the row would remove, or None."""

    __slots__ = ("kind", "name", "target", "text")

    def __init__(self, kind, name, target, text):
        self.kind = kind
        self.name = name
        self.target = target
        self.text = text


class Store:
    def __init__(self, path):
        self._path = path
        self._lock = threading.RLock()
        self._saveLock = threading.Lock()
        self._folder = os.path.join(os.path.dirname(path), DEVELOPERS_FOLDER)
        self._historyPath = os.path.join(os.path.dirname(path), HISTORY_FILE)
        self._written = {}
        self._known = set()
        self._targets = []
        self._data = {}
        self._developers = {}
        self._unseen = []
        self._history = []
        self._historyDirty = False
        self._titles = {}
        self._downloadFolder = ""
        self._token = ""
        self._interval = DEFAULT_INTERVAL
        self._alert = "speech"
        self._lastOwner = ""
        self._favorites = []
        self._view = "release"
        self._repoFormat = "full"
        self._lastRun = 0.0
        self._muted = {}
        self._groupNames = list(DEFAULT_GROUPS)
        self._groupOf = {}
        self._shownGroup = ALL_GROUPS
        self.loadError = None

    def load(self):
        self._loadHistory()
        if not os.path.isfile(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as stream:
                raw = json.load(stream)
            targets = [str(item) for item in raw.get("targets", []) if parseTarget(str(item)) == str(item)]
            data = raw.get("data", {})
            developers = raw.get("developers", {})
            unseen = raw.get("unseen", [])
            titles = raw.get("titles", {})
            folder = raw.get("downloadFolder", "")
            token = raw.get("token", "")
            resetEtags = int(raw.get("version", 1)) < ETAG_RESET_BELOW
            interval = int(raw.get("interval", DEFAULT_INTERVAL))
            alert = str(raw.get("alert", "speech"))
            lastOwner = raw.get("lastOwner", "")
            favorites = raw.get("favorites", [])
            view = raw.get("view", "release")
            repoFormat = raw.get("repoFormat", "full")
            lastRun = _toFloat(raw.get("lastRun"))
            muted = raw.get("muted", {})
            groupNames = _cleanGroupNames(raw.get("groups"))
            groupOf = _cleanGroupOf(raw.get("groupOf"), groupNames)
            shownGroup = raw.get("shownGroup", ALL_GROUPS)
            if (
                not isinstance(data, dict) or not isinstance(developers, dict)
                or not isinstance(unseen, list) or not isinstance(titles, dict)
            ):
                raise ValueError("stored data has the wrong shape")
        except (OSError, ValueError, AttributeError, TypeError) as error:
            self.loadError = error
            self._keepCopy(self._path)
            return
        with self._lock:
            self._targets = targets
            # Files of the older layout kept every developer in this one file; they are split on the next save.
            self._data = _cleanData(data)
            self._developers = _cleanDevelopers(developers)
            self._loadDeveloperFiles()
            if resetEtags:
                for entry in self._data.values():
                    entry["etag"] = None
            self._titles = _cleanTitles(titles)
            self._downloadFolder = folder if isinstance(folder, str) and os.path.isabs(folder) else ""
            self._token = token if isinstance(token, str) and isValidToken(token) else ""
            self._unseen = _cleanUnseen(unseen, time.time())
            self._interval = interval if interval in INTERVAL_MINUTES else DEFAULT_INTERVAL
            self._alert = alert if alert in ALERT_MODES else "speech"
            self._lastOwner = lastOwner if isinstance(lastOwner, str) else ""
            self._favorites = _cleanFavorites(favorites)
            self._view = view if view in VIEWS else "release"
            self._repoFormat = repoFormat if repoFormat in REPO_FORMATS else "full"
            self._lastRun = min(max(lastRun, 0.0), time.time())
            self._muted = _cleanMuted(muted)
            self._groupNames = groupNames
            self._groupOf = groupOf
            self._shownGroup = shownGroup if shownGroup == NO_GROUP or shownGroup in groupNames else ALL_GROUPS
            self._prune()

    def _loadHistory(self):
        """Read the stored release notifications; a damaged file is kept as a copy and the list starts empty."""
        if not os.path.isfile(self._historyPath):
            return
        try:
            with open(self._historyPath, "r", encoding="utf-8") as stream:
                raw = json.load(stream)
            items = raw.get("items", [])
            if not isinstance(items, list):
                raise ValueError("stored history has the wrong shape")
        except (OSError, ValueError, AttributeError, TypeError) as error:
            log.warning("GithubTracker: could not read the notification history: %r" % (error,))
            self._keepCopy(self._historyPath)
            return
        with self._lock:
            self._history = _cleanHistory(items)

    def _loadDeveloperFiles(self):
        """Merge the file of every developer from the Developers folder into memory."""
        _renameDeveloperFiles(self._folder)
        try:
            # A file that could not be renamed is still read; the short name comes later in the order and wins
            names = sorted(
                (name for name in os.listdir(self._folder) if name.lower().endswith(".json")),
                key=lambda name: (not name.startswith(ADDON_NAME + "_"), name.lower()),
            )
        except OSError:
            return
        for name in names:
            path = os.path.join(self._folder, name)
            try:
                with open(path, "r", encoding="utf-8") as stream:
                    raw = json.load(stream)
                owner = raw["owner"]
                repos = raw.get("repos", {})
                developer = raw.get("developer")
                if not isinstance(owner, str) or not isinstance(repos, dict):
                    raise ValueError("developer file has the wrong shape")
                self._data.update(_cleanData(repos))
                self._known.add(name)
                if isinstance(developer, dict):
                    self._developers.update(_cleanDevelopers({repoKey(owner): developer}))
            except (OSError, ValueError, KeyError, AttributeError, TypeError) as error:
                log.warning("GithubTracker: could not read %s: %r" % (name, error))
                self._keepCopy(path)

    def _keepCopy(self, path):
        try:
            os.replace(path, path + ".bak")
        except OSError:
            log.debugWarning("GithubTracker: could not keep a copy of a damaged file", exc_info=True)

    def _developerTexts(self):
        """For each developer file name: the full text and the text without the times that change on every check."""
        owners = {}
        for key, entry in self._data.items():
            owner = key.split("/", 1)[0]
            owners.setdefault(owner, {"developer": None, "repos": {}})["repos"][key] = entry
        for key, entry in self._developers.items():
            owners.setdefault(key, {"developer": None, "repos": {}})["developer"] = entry
        texts = {}
        for owner, content in owners.items():
            full = {"version": DEVELOPER_FILE_VERSION, "owner": owner, "developer": content["developer"], "repos": content["repos"]}
            stable = {
                "version": DEVELOPER_FILE_VERSION,
                "owner": owner,
                "developer": self._without(content["developer"]),
                "repos": {key: self._without(entry) for key, entry in content["repos"].items()},
            }
            texts[developerFileName(owner)] = (
                json.dumps(full, ensure_ascii=False), json.dumps(stable, ensure_ascii=False),
            )
        return texts

    @staticmethod
    def _without(entry):
        if not isinstance(entry, dict):
            return entry
        return {key: value for key, value in entry.items() if key not in VOLATILE_FIELDS}

    def save(self, force=False):
        """Write the settings file and the file of each developer whose data changed (all of them when forced)."""
        with self._lock:
            payload = {
                "version": STORE_VERSION,
                "interval": self._interval,
                "alert": self._alert,
                "targets": list(self._targets),
                "unseen": self._unseen[-UNSEEN_KEPT:],
                "titles": self._titles,
                "downloadFolder": self._downloadFolder,
                "token": self._token,
                "lastOwner": self._lastOwner,
                "favorites": list(self._favorites),
                "view": self._view,
                "repoFormat": self._repoFormat,
                "lastRun": self._lastRun,
                "muted": dict(self._muted),
                "groups": list(self._groupNames),
                "groupOf": dict(self._groupOf),
                "shownGroup": self._shownGroup,
            }
            text = json.dumps(payload, ensure_ascii=False)
            developerTexts = self._developerTexts()
            historyText = None
            if self._historyDirty:
                historyText = json.dumps(
                    {"version": HISTORY_FILE_VERSION, "items": list(self._history)}, ensure_ascii=False,
                )
                self._historyDirty = False
        with self._saveLock:
            if historyText is not None:
                try:
                    self._writeFile(self._historyPath, historyText)
                except OSError:
                    with self._lock:
                        self._historyDirty = True
                    raise
            self._writeFile(self._path, text)
            for name, (full, stable) in developerTexts.items():
                if not force and self._written.get(name) == stable:
                    continue
                self._writeFile(os.path.join(self._folder, name), full)
                self._written[name] = stable
                self._known.add(name)
            self._removeStaleFiles(developerTexts)

    def _writeFile(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temporary, path)

    def _removeStaleFiles(self, wanted):
        """Delete the files this store wrote or read for developers that are no longer tracked; other files stay."""
        for name in sorted(self._known - set(wanted)):
            path = os.path.join(self._folder, name)
            if os.path.isfile(path):
                try:
                    os.unlink(path)
                except OSError as error:
                    log.warning("GithubTracker: could not remove %s: %r" % (name, error))
                    continue
            self._known.discard(name)
            self._written.pop(name, None)

    @property
    def interval(self):
        with self._lock:
            return self._interval

    def setInterval(self, minutes):
        with self._lock:
            self._interval = minutes if minutes in INTERVAL_MINUTES else DEFAULT_INTERVAL

    @property
    def downloadFolder(self):
        with self._lock:
            return self._downloadFolder

    def setDownloadFolder(self, folder):
        """Returns False when the folder is not a full path. An empty folder means the Downloads folder."""
        folder = (folder or "").strip()
        if folder and not os.path.isabs(folder):
            return False
        with self._lock:
            self._downloadFolder = folder
        return True

    @property
    def token(self):
        with self._lock:
            return self._token

    def setToken(self, token):
        """Returns False when the text is not a token. An empty text removes the token."""
        token = (token or "").strip()
        if token and not isValidToken(token):
            return False
        with self._lock:
            self._token = token
        return True

    @property
    def alert(self):
        with self._lock:
            return self._alert

    def setAlert(self, mode):
        with self._lock:
            self._alert = mode if mode in ALERT_MODES else "speech"

    @property
    def targets(self):
        with self._lock:
            return list(self._targets)

    def addTarget(self, target):
        """Returns False when the target is already tracked."""
        with self._lock:
            if any(repoKey(item) == repoKey(target) for item in self._targets):
                return False
            self._targets.append(target)
            return True

    def isTracked(self, target):
        """True when the developer or repository is already followed, also as a repository of a followed developer."""
        with self._lock:
            key = repoKey(target)
            if any(repoKey(item) == key for item in self._targets):
                return True
            if isDeveloper(target):
                return False
            return any(isDeveloper(item) and repoKey(item) == repoKey(ownerOf(target)) for item in self._targets)

    def removeTarget(self, target):
        with self._lock:
            self._targets = [item for item in self._targets if repoKey(item) != repoKey(target)]
            self._prune()
            self._dropUntrackedFavorites()
            self._dropUntrackedMuted()

    def _isFav(self, name):
        return any(repoKey(item) == repoKey(name) for item in self._favorites)

    def isFavorite(self, name):
        with self._lock:
            return self._isFav(name)

    def addFavorite(self, name):
        """Star a repository. Returns False when it was starred already."""
        with self._lock:
            if self._isFav(name):
                return False
            self._favorites.append(name)
            return True

    def removeFavorite(self, name):
        with self._lock:
            before = len(self._favorites)
            self._favorites = [item for item in self._favorites if repoKey(item) != repoKey(name)]
            return len(self._favorites) != before

    def removeFavoritesOf(self, owner):
        """Un-star every repository of a developer. Returns how many there were."""
        with self._lock:
            before = len(self._favorites)
            self._favorites = [item for item in self._favorites if repoKey(ownerOf(item)) != repoKey(owner)]
            return before - len(self._favorites)

    def _isMuted(self, name):
        """A repository follows its own choice, else its developer's; a developer has only its own."""
        key = repoKey(name)
        if key in self._muted:
            return self._muted[key]
        return self._muted.get(repoKey(ownerOf(name)), False)

    def isMuted(self, name):
        with self._lock:
            return self._isMuted(name)

    def setMuted(self, target, muted):
        """Mute or unmute the notifications of a developer or a repository. Nothing is stored when it equals the default.

        A choice for a developer replaces the choices stored for each of its repositories."""
        with self._lock:
            if isDeveloper(target):
                prefix = repoKey(target) + "/"
                self._muted = {key: value for key, value in self._muted.items() if not key.startswith(prefix)}
            parent = False if isDeveloper(target) else self._muted.get(repoKey(ownerOf(target)), False)
            if muted == parent:
                self._muted.pop(repoKey(target), None)
            else:
                self._muted[repoKey(target)] = muted

    def _dropUntrackedMuted(self):
        owners = {repoKey(ownerOf(item)) for item in self._targets}
        self._muted = {key: value for key, value in self._muted.items() if repoKey(ownerOf(key)) in owners}

    def _dropUntrackedFavorites(self):
        keys = {repoKey(name) for name in self.trackedRepos()}
        self._favorites = [name for name in self._favorites if repoKey(name) in keys]

    @property
    def groupNames(self):
        with self._lock:
            return list(self._groupNames)

    @property
    def shownGroup(self):
        with self._lock:
            return self._shownGroup

    def setShownGroup(self, group):
        with self._lock:
            self._shownGroup = group if group == NO_GROUP or group in self._groupNames else ALL_GROUPS

    def groupOf(self, owner):
        """The group of a developer, or an empty text."""
        with self._lock:
            return self._groupOf.get(repoKey(owner), "")

    def setGroup(self, owner, group):
        with self._lock:
            if group in self._groupNames:
                self._groupOf[repoKey(owner)] = group
            else:
                self._groupOf.pop(repoKey(owner), None)

    def findGroup(self, name):
        """The stored spelling of a group name, or None."""
        with self._lock:
            key = cleanGroupName(name).casefold()
            return next((item for item in self._groupNames if item.casefold() == key), None)

    def addGroup(self, name):
        """Returns the new group name, or None when it is empty or already used."""
        with self._lock:
            name = cleanGroupName(name)
            if not name or self.findGroup(name) is not None:
                return None
            self._groupNames.append(name)
            return name

    def renameGroup(self, old, new):
        """Returns the new name, or None when it is empty or belongs to another group."""
        with self._lock:
            new = cleanGroupName(new)
            if not new or old not in self._groupNames or self.findGroup(new) not in (None, old):
                return None
            self._groupNames[self._groupNames.index(old)] = new
            self._groupOf = {key: new if value == old else value for key, value in self._groupOf.items()}
            if self._shownGroup == old:
                self._shownGroup = new
            return new

    def deleteGroup(self, name):
        """The developers of a deleted group stay tracked and have no group."""
        with self._lock:
            if name not in self._groupNames:
                return
            self._groupNames.remove(name)
            self._groupOf = {key: value for key, value in self._groupOf.items() if value != name}
            if self._shownGroup == name:
                self._shownGroup = ALL_GROUPS

    def isShown(self, owner):
        """True when the Group box lets the developer through."""
        with self._lock:
            if self._shownGroup == ALL_GROUPS:
                return True
            return (self.groupOf(owner) or NO_GROUP) == self._shownGroup

    @property
    def view(self):
        with self._lock:
            return self._view

    def setView(self, view):
        with self._lock:
            self._view = view if view in VIEWS else "release"

    @property
    def lastRun(self):
        """When the last check ran (any session); the background timer counts from it."""
        with self._lock:
            return self._lastRun

    def setLastRun(self, stamp):
        with self._lock:
            self._lastRun = stamp

    @property
    def repoFormat(self):
        with self._lock:
            return self._repoFormat

    def setRepoFormat(self, repoFormat):
        with self._lock:
            self._repoFormat = repoFormat if repoFormat in REPO_FORMATS else "full"

    @property
    def lastOwner(self):
        with self._lock:
            return self._lastOwner

    def setLastOwner(self, name):
        with self._lock:
            self._lastOwner = name if isinstance(name, str) else ""

    def titleOf(self, owner):
        """The title shown for an owner: the display name, else the owner name."""
        with self._lock:
            return self._titles.get(repoKey(owner)) or owner

    def setTitle(self, owner, title):
        """Returns True when the stored title changed. An empty title, or the owner name itself, clears it."""
        title = (title or "").strip()[:TITLE_MAX]
        key = repoKey(owner)
        with self._lock:
            if not title or title == owner:
                return self._titles.pop(key, None) is not None
            if self._titles.get(key) == title:
                return False
            self._titles[key] = title
            return True

    def latestAssets(self, repo):
        """The downloadable files of the latest release of a repository."""
        with self._lock:
            entry = self._data.get(repoKey(repo))
            latest = latestOf(entry["recent"]) if entry else None
            return [dict(asset) for asset in latest["assets"]] if latest else []

    def reposOf(self, developer):
        """The repositories read from the list of a developer."""
        with self._lock:
            return self._developerRepos(developer)

    def fetchedAt(self, target):
        """When a developer list or a repository was last read from GitHub; 0 when never."""
        with self._lock:
            entries = self._developers if isDeveloper(target) else self._data
            entry = entries.get(repoKey(target))
            return _toFloat(entry.get("fetched")) if entry else 0.0

    def needsForkCheck(self, repo):
        """A repository the user added by name is asked about once, so a fork can be left out."""
        with self._lock:
            if all(repoKey(item) != repoKey(repo) for item in self._targets):
                return False
            entry = self._data.get(repoKey(repo))
            return not (entry and entry.get("checked"))

    def dueForCheck(self, repo, now):
        """False while a quiet repository waits for its next background check."""
        with self._lock:
            entry = self._data.get(repoKey(repo))
            return entry is None or entry["ids"] is None or now >= entry["next"]

    def markChecked(self, repo):
        with self._lock:
            entry = self._data.get(repoKey(repo))
            if entry is None:
                entry = self._data[repoKey(repo)] = {
                    "etag": None, "fetched": 0, "ids": None, "recent": [], "error": None, "checked": False,
                    "next": 0.0,
                }
            entry["checked"] = True

    def dropRepo(self, repo):
        """Stop tracking a repository the user added by name."""
        with self._lock:
            self._targets = [item for item in self._targets if repoKey(item) != repoKey(repo)]
            self._prune()

    def _developerRepos(self, developer):
        entry = self._developers.get(repoKey(developer))
        return list(entry["names"]) if entry else []

    def trackedRepos(self):
        """Every repository to check, without repeats: the listed ones and those of followed developers."""
        with self._lock:
            names = []
            seen = set()
            for target in self._targets:
                for name in ([target] if not isDeveloper(target) else self._developerRepos(target)):
                    if repoKey(name) not in seen:
                        seen.add(repoKey(name))
                        names.append(name)
            return names

    def _prune(self):
        keys = {repoKey(name) for name in self.trackedRepos()}
        developers = {repoKey(item) for item in self._targets if isDeveloper(item)}
        self._data = {key: value for key, value in self._data.items() if key in keys}
        self._developers = {key: value for key, value in self._developers.items() if key in developers}
        self._unseen = [item for item in self._unseen if repoKey(item["repo"]) in keys]
        owners = {repoKey(ownerOf(item)) for item in self._targets}
        self._titles = {key: value for key, value in self._titles.items() if key in owners}
        self._groupOf = {key: value for key, value in self._groupOf.items() if key in owners}

    def etagOfRepo(self, name):
        with self._lock:
            entry = self._data.get(repoKey(name))
            return entry["etag"] if entry and entry.get("ids") is not None else None

    def etagOfDeveloper(self, developer):
        with self._lock:
            entry = self._developers.get(repoKey(developer))
            return entry["etag"] if entry else None

    def applyDeveloper(self, developer, result, now):
        """Store the repository list of a developer. Returns the repositories that were not there before."""
        with self._lock:
            if all(repoKey(item) != repoKey(developer) for item in self._targets):
                return []
            key = repoKey(developer)
            entry = self._developers.get(key)
            if result.status == "notModified":
                if entry:
                    entry["fetched"] = now
                    entry["error"] = None
                return []
            if result.status != "ok":
                if entry is None:
                    entry = self._developers[key] = {"etag": None, "names": [], "fetched": 0, "error": None, "known": False}
                entry["error"] = {"kind": result.errorKind or "http", "detail": result.detail}
                return []
            before = {repoKey(name) for name in entry["names"]} if entry and entry.get("known") else None
            self._developers[key] = {
                "etag": result.etag, "names": list(result.items), "fetched": now, "error": None, "known": True,
            }
            self._prune()
            if before is None:
                return []
            added = [name for name in result.items if repoKey(name) not in before]
            for name in added:
                self._addUnseen(name, 0, "", False, "https://github.com/" + name, "repo")
            # Muting only silences announcements, so muted entries are recorded above and left out here
            return [name for name in added if not self._isMuted(name)]

    def applyReleases(self, name, result, now):
        """Store the releases of a repository. Returns the releases that were not there at the previous fetch."""
        with self._lock:
            key = repoKey(name)
            if all(repoKey(item) != key for item in self.trackedRepos()):
                return []
            entry = self._data.get(key)
            if entry is None:
                entry = self._data[key] = {
                    "etag": None, "fetched": 0, "ids": None, "recent": [], "error": None, "checked": False,
                    "next": 0.0,
                }
            if result.status == "notModified":
                entry["fetched"] = now
                entry["error"] = None
                entry["next"] = now + recheckDelay(latestOf(entry["recent"]), False, now)
                return []
            if result.status != "ok":
                entry["error"] = {"kind": result.errorKind or "http", "detail": result.detail}
                entry["next"] = 0.0
                return []
            previous = set(entry["ids"]) if entry["ids"] is not None else None
            entry["ids"] = [release["id"] for release in result.items]
            entry["recent"] = result.items[:RECENT_KEPT]
            entry["etag"] = result.etag
            entry["fetched"] = now
            entry["error"] = None
            if previous is None:
                entry["next"] = now + recheckDelay(latestOf(entry["recent"]), False, now)
                return []
            added = [release for release in result.items if release["id"] not in previous]
            entry["next"] = now + recheckDelay(latestOf(entry["recent"]), bool(added), now)
            for release in added:
                self._addUnseen(name, release["id"], release["tag"], release["prerelease"], release["url"], "release")
            # GitHub lists the newest release first, so the oldest of a batch is remembered first
            for release in reversed(added):
                self._addHistory(name, release, now)
            return [] if self._isMuted(name) else added

    def _addUnseen(self, repo, releaseId, tag, prerelease, url, kind):
        self._unseen.append({
            "repo": repo, "id": releaseId, "tag": tag, "prerelease": prerelease, "url": url, "kind": kind,
            "time": time.time(), "shown": 0.0,
        })
        del self._unseen[:-UNSEEN_KEPT]

    def _addHistory(self, repo, release, now):
        """Remember a release notification; the last HISTORY_KEPT are kept. Runs with the lock held."""
        if any(item["id"] == release["id"] and repoKey(item["repo"]) == repoKey(repo) for item in self._history):
            return
        self._history.append({
            "repo": repo, "id": release["id"], "tag": release["tag"], "prerelease": release["prerelease"],
            "url": release["url"], "published": release["published"], "notes": release["notes"],
            "assets": [dict(asset) for asset in release["assets"]], "time": now,
        })
        del self._history[:-HISTORY_KEPT]
        self._historyDirty = True

    def reportToday(self, now):
        """The release notifications received today (local date), newest first."""
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        with self._lock:
            items = [
                dict(item) for item in reversed(self._history)
                if time.strftime("%Y-%m-%d", time.localtime(item["time"])) == today
            ]
        items.sort(key=lambda item: item["time"], reverse=True)
        # Sections in the order of the groups, developers without a group last; newest first inside each
        with self._lock:
            order = {name: index for index, name in enumerate(self._groupNames)}
            items.sort(key=lambda item: order.get(self.groupOf(ownerOf(item["repo"])), len(order)))
        return items

    def markSeen(self, repo=None):
        with self._lock:
            if repo is None:
                self._unseen = []
                return
            self._unseen = [item for item in self._unseen if repoKey(item["repo"]) != repoKey(repo)]

    @staticmethod
    def _isActive(item, now):
        """The new label of a notification shows until NEW_LIFESPAN after a dialog first listed it."""
        return not item["shown"] or now - item["shown"] < NEW_LIFESPAN

    def unseenCount(self, repo):
        """How many notifications of the repository still carry the new label."""
        now = time.time()
        with self._lock:
            return sum(
                1 for item in self._unseen if repoKey(item["repo"]) == repoKey(repo) and self._isActive(item, now)
            )

    def unseenReleaseIds(self, repo):
        now = time.time()
        with self._lock:
            return {
                item["id"] for item in self._unseen
                if item["kind"] == "release" and repoKey(item["repo"]) == repoKey(repo) and self._isActive(item, now)
            }

    def markShown(self, pairs=None, shownGroupOnly=False):
        """Start the 24 hours of the new label for notifications a dialog has just listed (all without pairs)."""
        now = time.time()
        with self._lock:
            for item in self._unseen:
                if item["shown"] or (shownGroupOnly and not self.isShown(ownerOf(item["repo"]))):
                    continue
                if pairs is None or (repoKey(item["repo"]), item["id"]) in pairs:
                    item["shown"] = now

    def _newState(self, repo, now):
        """(rank, newest time): rank 0 while the new label shows, 1 when only expired notifications are left, 2 otherwise."""
        active = False
        newest = 0.0
        for item in self._unseen:
            if repoKey(item["repo"]) != repoKey(repo):
                continue
            newest = max(newest, item["time"])
            if self._isActive(item, now):
                active = True
        if active:
            return 0, newest
        return (1, newest) if newest else (2, 0.0)

    def totalUnseen(self):
        with self._lock:
            return len(self._unseen)

    def recentOf(self, repo):
        with self._lock:
            entry = self._data.get(repoKey(repo))
            return list(entry["recent"]) if entry else []

    def developerNames(self, developer):
        with self._lock:
            return self._developerRepos(developer)

    def _groups(self):
        """Tracked entries grouped by owner, in the order they were added."""
        groups = []
        index = {}
        for target in self._targets:
            owner = ownerOf(target)
            group = index.get(repoKey(owner))
            if group is None:
                group = index[repoKey(owner)] = {"owner": owner, "developer": None, "names": []}
                groups.append(group)
            if isDeveloper(target):
                group["developer"] = target
                names = self._developerRepos(target)
            else:
                names = [target]
            for name in names:
                if all(repoKey(known) != repoKey(name) for known in group["names"]):
                    group["names"].append(name)
        return groups

    def _allNames(self, favoritesOnly=False):
        names = []
        seen = set()
        for group in self._groups():
            if not favoritesOnly and not self.isShown(group["owner"]):
                continue
            for name in group["names"]:
                if favoritesOnly and not self._isFav(name):
                    continue
                if repoKey(name) not in seen:
                    seen.add(repoKey(name))
                    names.append(name)
        return names

    def ownerKeys(self, owner):
        """The texts a search looks at for one developer: its title, its name and its repository names."""
        with self._lock:
            keys = [self.titleOf(owner), owner]
            for group in self._groups():
                if repoKey(group["owner"]) == repoKey(owner):
                    keys.extend(shortName(name) for name in group["names"])
            return keys

    def _developerEntry(self, group, favoritesOnly, now):
        """(rank, -newest time, row) of one developer, or None when the Favorite page has nothing of it. Lock held."""
        names = [name for name in group["names"] if not favoritesOnly or self._isFav(name)]
        if favoritesOnly and not names:
            return None
        text = self.titleOf(group["owner"])
        entry = self._developers.get(repoKey(group["developer"])) if group["developer"] else None
        if entry is not None and entry["error"]:
            text += ", " + _("error: {reason}").format(
                reason=errorText(entry["error"]["kind"], entry["error"]["detail"]),
            )
        states = [self._newState(name, now) for name in names]
        rank = min((state[0] for state in states), default=2)
        newest = max((state[1] for state in states), default=0.0)
        if rank == 0:
            text += ", " + _("new")
        if self._isMuted(group["owner"]):
            text += ", " + _("muted")
        return rank, -newest, Row("developer", group["owner"], group["developer"], text)

    def owners(self, favoritesOnly=False):
        """The All row, the New releases row (Release page), then one row per developer, the newest update on top.

        With favoritesOnly only the starred repositories count and developers without one are left out."""
        now = time.time()
        with self._lock:
            groups = sorted(self._groups(), key=lambda item: (self.titleOf(item["owner"]).casefold(), item["owner"].casefold()))
            if not favoritesOnly:
                groups = [group for group in groups if self.isShown(group["owner"])]
            entries = [entry for entry in (self._developerEntry(group, favoritesOnly, now) for group in groups) if entry]
            entries.sort(key=lambda item: (item[0], item[1]))
            names = self._allNames(favoritesOnly)
            template = _("All, favorites: {count}") if favoritesOnly else _("All, repositories: {count}")
            allText = template.format(count=len(names))
            newCount = sum(1 for name in names if self._newState(name, now)[0] == 0)
            if newCount:
                allText += ", " + _("new")
            fixed = [Row("all", ALL_OWNER, None, allText)]
            if not favoritesOnly:
                fixed.append(Row("new", NEW_OWNER, None, _("New releases, {count}").format(count=newCount)))
            return fixed + [item[2] for item in entries]

    def repoRows(self, owner, favoritesOnly=False):
        """One row per repository of a developer, or of every developer for ALL_OWNER. Lately updated ones come first."""
        now = time.time()
        with self._lock:
            explicit = {repoKey(item): item for item in self._targets if not isDeveloper(item)}
            if repoKey(owner) in (repoKey(ALL_OWNER), repoKey(NEW_OWNER)):
                names = self._allNames(favoritesOnly)
                if repoKey(owner) == repoKey(NEW_OWNER):
                    names = [name for name in names if self._newState(name, now)[0] == 0]
                full = self._repoFormat == "full"
            else:
                names = []
                full = False
                for group in self._groups():
                    if repoKey(group["owner"]) == repoKey(owner):
                        names = [name for name in group["names"] if not favoritesOnly or self._isFav(name)]
                        break
            rows = [self._repoRow(name, explicit.get(repoKey(name)), full, not favoritesOnly) for name in names]
            keys = {}
            for row in rows:
                rank, newest = self._newState(row.name, now)
                keys[row.name] = (rank, -newest)
            rows.sort(key=lambda row: keys[row.name])
            return rows

    def removeOwner(self, owner):
        """Stop tracking a developer and every repository listed under that name."""
        with self._lock:
            self._targets = [item for item in self._targets if repoKey(ownerOf(item)) != repoKey(owner)]
            self._prune()
            self._dropUntrackedFavorites()
            self._dropUntrackedMuted()

    def _repoRow(self, name, target, full=False, marked=True):
        label = name if full else shortName(name)
        entry = self._data.get(repoKey(name))
        if entry is None or entry["ids"] is None:
            if entry and entry["error"]:
                reason = errorText(entry["error"]["kind"], entry["error"]["detail"])
                return Row("repo", name, target, _("{name}, error: {reason}").format(name=label, reason=reason))
            return Row("repo", name, target, _("{name}, waiting").format(name=label))
        newest = entry["recent"][0] if entry["recent"] else None
        if newest is None:
            text = _("{name}, no releases").format(name=label)
        else:
            text = _("{name} {tag}").format(name=label, tag=newest["tag"])
            if newest["prerelease"]:
                text += " " + _("(pre-release)")
                stable = latestOf(entry["recent"])
                if stable is not None and not stable["prerelease"]:
                    text += ", " + _("stable {tag}").format(tag=stable["tag"])
        if entry["error"]:
            text += ", " + _("check failed: {reason}").format(
                reason=errorText(entry["error"]["kind"], entry["error"]["detail"]),
            )
        if self.unseenCount(name):
            text += ", " + _("new")
        if marked and self._isFav(name):
            text += ", " + _("favorite")
        if self._isMuted(name):
            text += ", " + _("muted")
        return Row("repo", name, target, text)


class CycleResult:
    def __init__(self, manual):
        self.manual = manual
        self.checked = 0
        self.failed = 0
        self.errors = []
        self.newReleases = []
        self.newRepos = []
        self.skippedForks = []
        self.waiting = 0
        self.rateLimitedUntil = None
        self.aborted = False
        self.saveError = None


class _ProgressBeeper:
    """Beeps every couple of seconds while a manual check runs; the thread only decides when."""

    def __init__(self):
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="GithubTrackerBeeper", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while True:
            wx.CallAfter(tones.beep, 600, 40)
            if self._stop.wait(PROGRESS_INTERVAL):
                break


def _moveFile(source, target):
    """Move a file to a new place; the old copy goes away only after the new one is there."""
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(source, target)
    if os.path.isfile(source) or not os.path.isfile(target):
        raise OSError("move of %s did not finish" % os.path.basename(source))


def relocatePreviousFiles(configPath, home):
    """Move the settings and developer files from the old folder into the home of the add-on. A second run does nothing."""
    oldHome = os.path.join(configPath, "ChaiChaimee", PREVIOUS_HOME)
    oldSettings = os.path.join(oldHome, PREVIOUS_SETTINGS_FILE)
    newSettings = os.path.join(home, SETTINGS_FILE)
    if not os.path.isfile(oldSettings) or os.path.exists(newSettings):
        return
    oldFolder = os.path.join(oldHome, DEVELOPERS_FOLDER)
    try:
        moved = 0
        if os.path.isdir(oldFolder):
            for name in sorted(os.listdir(oldFolder)):
                if not name.lower().endswith(".json"):
                    continue
                stem = name[:-5]
                newName = name if name.startswith(ADDON_NAME + "_") else "%s_%s.json" % (ADDON_NAME, stem)
                _moveFile(os.path.join(oldFolder, name), os.path.join(home, DEVELOPERS_FOLDER, newName))
                moved += 1
            if not os.listdir(oldFolder):
                os.rmdir(oldFolder)
        _moveFile(oldSettings, newSettings)
        log.info("GithubTracker: moved the settings and %d developer files to %s" % (moved, home))
    except OSError as error:
        log.warning("GithubTracker: could not move the earlier files: %r" % (error,))


class Tracker:
    def __init__(self):
        home = os.path.join(globalVars.appArgs.configPath, "ChaiChaimee", ADDON_NAME)
        relocatePreviousFiles(globalVars.appArgs.configPath, home)
        self.store = Store(os.path.join(home, SETTINGS_FILE))
        self.store.load()
        setAccessToken(self.store.token)
        if self.store.loadError is not None:
            log.warning("GithubTracker: could not read the stored data: %r" % (self.store.loadError,))
        self._terminated = False
        self._cycleLock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self._startedAt = 0.0
        self._lastRun = 0.0
        self._blockedUntil = 0.0
        # Targets asked in this session, so one that always fails does not stay first in line
        self._tried = {}
        # True once a background problem has been spoken; a clean check clears it
        self._problemSpoken = False
        self._beeper = None
        self._manualDone = None

    def start(self):
        release_download.prepare()
        self._startedAt = time.time()
        self._lastRun = min(self.store.lastRun, self._startedAt)
        self._thread = threading.Thread(target=self._loop, name="GithubTrackerLoop", daemon=True)
        self._thread.start()

    def stop(self):
        release_download.stop()
        self._terminated = True
        self._stop.set()
        self._wake.set()
        self._stopBeeper()
        try:
            self.store.save(force=True)
        except OSError:
            log.warning("GithubTracker: could not save the stored data", exc_info=True)

    def reschedule(self):
        self._wake.set()

    def _stopBeeper(self):
        if self._beeper is not None:
            self._beeper.stop()
            self._beeper = None

    def _loop(self):
        while not self._stop.is_set():
            interval = self.store.interval * 60
            if interval <= 0:
                self._wake.wait()
                self._wake.clear()
                continue
            due = max(self._lastRun + interval, self._startedAt + STARTUP_DELAY, self._blockedUntil)
            timeout = due - time.time()
            if timeout > 0 and self._wake.wait(timeout):
                self._wake.clear()
                continue
            if self._stop.is_set():
                break
            if not self._cycleLock.acquire(False):
                # A manual check is running; look again shortly.
                if self._wake.wait(5):
                    self._wake.clear()
                continue
            self._cycle(False)

    def checkNow(self, onDone=None):
        """Start a check of everything tracked in a worker thread. Returns False when none can start."""
        if not self.store.targets:
            ui.message(_("Nothing tracked"))
            return False
        if not self._cycleLock.acquire(False):
            ui.message(_("Already checking"))
            return False
        self._stopBeeper()
        self._manualDone = onDone
        self._beeper = _ProgressBeeper()
        self._beeper.start()
        threading.Thread(target=self._cycle, args=(True,), name="GithubTrackerManual", daemon=True).start()
        return True

    def checkAdded(self, target, onDone=None):
        """Check only a target that has just been added, beside any check of everything that is running."""
        threading.Thread(
            target=self._checkAddedTarget, args=(target, onDone), name="GithubTrackerAdded", daemon=True,
        ).start()

    def _checkAddedTarget(self, target, onDone):
        result = CycleResult(True)
        halt = threading.Event()
        lock = threading.Lock()
        try:
            if time.time() < self._blockedUntil:
                result.rateLimitedUntil = self._blockedUntil
            elif isDeveloper(target):
                self._checkDeveloper(target, result, lock, halt)
                if not halt.is_set():
                    self._runBounded(
                        self.store.reposOf(target), lambda name: self._checkRepo(name, result, lock, halt),
                        halt, result, lock,
                    )
            else:
                self._checkRepo(target, result, lock, halt)
        except Exception:
            log.error("GithubTracker: the check of %s failed" % (target,), exc_info=True)
            result.failed += 1
        if result.aborted or self._terminated:
            return
        try:
            self.store.save()
        except OSError:
            log.warning("GithubTracker: could not save the stored data", exc_info=True)
        log.info("GithubTracker: added target checked, checked %d, failed %d" % (result.checked, result.failed))
        wx.CallAfter(self._handleAddedDone, target, result, onDone)

    def _handleAddedDone(self, target, result, onDone):
        if self._terminated:
            return
        problem = self._problemText(result)
        if not problem and result.errors:
            problem = _("Check failed: {reason}").format(reason=errorText(result.errors[0][1], result.errors[0][2]))
        text = self._newText(result) or problem
        if not text:
            text = _("Checked {name}, repositories: {count}").format(name=target, count=result.checked)
        ui.message(text)
        if onDone is not None:
            onDone()
        refreshDialog()
        refreshReport()

    def _cycle(self, manual):
        """Runs with the cycle lock held and releases it."""
        result = CycleResult(manual)
        log.info("GithubTracker: check started, %s, interval %d minutes" % (
            "manual" if manual else "timer", self.store.interval,
        ))
        try:
            try:
                self._runCycle(result)
            except Exception:
                log.error("GithubTracker: check failed", exc_info=True)
                result.failed += 1
        finally:
            self._lastRun = time.time()
            self.store.setLastRun(self._lastRun)
            self._cycleLock.release()
        try:
            self.store.save()
        except OSError:
            log.warning("GithubTracker: could not save the time of the check", exc_info=True)
        log.info("GithubTracker: check done, checked %d, waiting %d, new releases %d, failed %d" % (
            result.checked, result.waiting, len(result.newReleases), result.failed,
        ))
        if result.rateLimitedUntil is not None:
            log.info("GithubTracker: rate limit until %s, token %s" % (
                time.strftime("%H:%M", time.localtime(result.rateLimitedUntil)),
                "set" if self.store.token else "not set",
            ))
        self._wake.set()
        if not result.aborted and not self._terminated:
            wx.CallAfter(self._handleCycleDone, result)

    def _blockForRate(self, result, fetched, now):
        until = fetched.rateReset if fetched.rateReset else now + (fetched.retryAfter or RATE_WAIT_DEFAULT)
        until = max(until, now + RATE_WAIT_MIN)
        self._blockedUntil = until
        result.rateLimitedUntil = until

    def _runCycle(self, result):
        now = time.time()
        if now < self._blockedUntil:
            result.rateLimitedUntil = self._blockedUntil
            return
        developers = [target for target in self.store.targets if isDeveloper(target)]
        repos = self.store.trackedRepos()
        halt = threading.Event()
        lock = threading.Lock()

        def check(target):
            if isDeveloper(target):
                self._checkDeveloper(target, result, lock, halt)
            else:
                self._checkRepo(target, result, lock, halt)

        # One queue, the longest unread first: a rate limit then never starves the same targets again and again
        queue = sorted(developers + repos, key=self._lastAsked)
        self._runBounded(queue, check, halt, result, lock)
        if not halt.is_set():
            # Repositories the developer lists have just brought in
            known = {repoKey(name) for name in repos}
            added = [name for name in self.store.trackedRepos() if repoKey(name) not in known]
            self._runBounded(added, check, halt, result, lock)
        if result.aborted:
            return
        order = {repoKey(target): index for index, target in enumerate(developers)}
        result.newRepos.sort(key=lambda name: order.get(repoKey(ownerOf(name)), 0))
        result.errors.sort(key=lambda item: order.get(repoKey(item[0]), 0))
        repoOrder = {repoKey(name): index for index, name in enumerate(self.store.trackedRepos())}
        result.newReleases.sort(key=lambda item: repoOrder.get(repoKey(item[0]), 0))
        result.skippedForks.sort(key=lambda name: repoOrder.get(repoKey(name), 0))
        try:
            self.store.save()
        except OSError as error:
            result.saveError = error

    def _runBounded(self, items, work, halt, result, lock):
        """Run work(item) for every item on at most MAX_CONCURRENT_FETCHES threads; no new item starts once halt is set."""
        pending = list(items)
        pendingLock = threading.Lock()

        def run():
            while not halt.is_set():
                with pendingLock:
                    if not pending:
                        return
                    item = pending.pop(0)
                try:
                    work(item)
                except Exception:
                    log.error("GithubTracker: the check of %s failed" % (item,), exc_info=True)
                    with lock:
                        result.failed += 1

        workers = [
            threading.Thread(target=run, name="GithubTrackerFetch", daemon=True)
            for _ in range(min(MAX_CONCURRENT_FETCHES, len(pending)))
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()

    def _checkDeveloper(self, target, result, lock, halt):
        if self._stop.is_set():
            with lock:
                result.aborted = True
            halt.set()
            return
        fetched = fetchDeveloperRepos(target, self.store.etagOfDeveloper(target))
        added = self.store.applyDeveloper(target, fetched, time.time())
        if fetched.status != "rateLimited":
            self._tried[repoKey(target)] = time.time()
        with lock:
            result.newRepos.extend(added)
            if fetched.status == "rateLimited":
                self._blockForRate(result, fetched, time.time())
                halt.set()
            elif fetched.status == "error":
                result.failed += 1
                result.errors.append((target, fetched.errorKind, fetched.detail))

    def _lastAsked(self, target):
        return max(self.store.fetchedAt(target), self._tried.get(repoKey(target), 0.0))

    def _checkRepo(self, name, result, lock, halt):
        if self._stop.is_set():
            with lock:
                result.aborted = True
            halt.set()
            return
        if self.store.needsForkCheck(name):
            info = fetchRepoInfo(name)
            if info.status == "rateLimited":
                with lock:
                    result.failed += 1
                    self._blockForRate(result, info, time.time())
                halt.set()
                return
            if info.status == "ok" and info.items[0]["fork"]:
                self.store.dropRepo(name)
                if not self.store.isMuted(name):
                    with lock:
                        result.skippedForks.append(name)
                return
            if info.status == "ok":
                self.store.markChecked(name)
        if not result.manual and not self.store.dueForCheck(name, time.time()):
            with lock:
                result.waiting += 1
            return
        with lock:
            result.checked += 1
        fetched = fetchReleases(name, self.store.etagOfRepo(name))
        now = time.time()
        added = self.store.applyReleases(name, fetched, now)
        if fetched.status != "rateLimited":
            self._tried[repoKey(name)] = now
        with lock:
            for release in added:
                result.newReleases.append((name, release["tag"], release["prerelease"]))
            if fetched.status in ("ok", "notModified"):
                return
            result.failed += 1
            result.errors.append((name, fetched.errorKind, fetched.detail))
            if fetched.status == "rateLimited":
                self._blockForRate(result, fetched, now)
                halt.set()

    def _handleCycleDone(self, result):
        if self._terminated:
            return
        if result.saveError is not None:
            log.warning("GithubTracker: could not save the stored data: %r" % (result.saveError,))
        if result.manual:
            self._stopBeeper()
            onDone, self._manualDone = self._manualDone, None
            ui.message(self._manualSummary(result))
            if onDone is not None:
                onDone()
        else:
            self._announceBackground(result)
        refreshDialog()
        refreshReport()

    def _releaseText(self, item):
        name, tag, prerelease = item
        text = "%s %s" % (name, tag)
        if prerelease:
            text += " " + _("(pre-release)")
        return text

    def _newText(self, result):
        parts = []
        starred = [item for item in result.newReleases if self.store.isFavorite(item[0])]
        others = [item for item in result.newReleases if not self.store.isFavorite(item[0])]
        if starred:
            parts.append(_("Favorite release: {releases}").format(
                releases=", ".join(self._releaseText(item) for item in starred),
            ))
        if others:
            parts.append(_("New release: {releases}").format(
                releases=", ".join(self._releaseText(item) for item in others),
            ))
        if result.newRepos:
            parts.append(_("New repository: {names}").format(names=", ".join(result.newRepos)))
        if result.skippedForks:
            parts.append(_("Fork skipped: {names}").format(names=", ".join(result.skippedForks)))
        return ". ".join(parts)

    def _problemText(self, result):
        if result.rateLimitedUntil:
            clock = time.strftime("%H:%M", time.localtime(result.rateLimitedUntil))
            return _("Rate limit. Try after {time}").format(time=clock)
        if result.checked and result.failed >= result.checked and result.errors:
            name, kind, detail = result.errors[0]
            return _("Check failed: {reason}").format(reason=errorText(kind, detail))
        return ""

    def _manualSummary(self, result):
        newText = self._newText(result)
        text = newText or self._problemText(result) or _("No new releases")
        if result.failed and not self._problemText(result):
            text += ". " + _("Failed: {failed}").format(failed=result.failed)
        return text

    def _announceBackground(self, result):
        newText = self._newText(result)
        problem = self._problemText(result)
        if not problem:
            # A check that asked nothing says nothing about whether the problem is gone
            if result.checked:
                self._problemSpoken = False
        elif not self._problemSpoken:
            self._problemSpoken = True
            if result.rateLimitedUntil and not self.store.token:
                problem = _("Rate limit. Add a GitHub token")
            newText = ". ".join(part for part in (newText, problem) if part)
        if not newText:
            return
        mode = self.store.alert
        starred = any(self.store.isFavorite(item[0]) for item in result.newReleases)
        if mode == "speech":
            tones.beep(1500 if starred else 1000, 60)
            ui.message(newText)
        elif mode == "beep":
            tones.beep(880, 60)
            tones.beep(1100, 60)
            if starred:
                tones.beep(1320, 60)

    def applyTarget(self, text, title=""):
        """Add a developer or a repository and set the display name of its owner.

        Returns invalid, added or same. An address that is already followed is skipped and changes nothing,
        not even the display name (the Edit item does that).
        """
        target = parseTarget(text)
        if target is None:
            return "invalid"
        if self.store.isTracked(target):
            return "same"
        self.store.setTitle(ownerOf(target), title)
        self.store.addTarget(target)
        try:
            self.store.save()
        except OSError:
            log.warning("GithubTracker: could not save the stored data", exc_info=True)
        return "added"


def start():
    global _tracker
    if _tracker is not None:
        return
    _tracker = Tracker()
    _tracker.start()


def stop():
    global _tracker
    closeDialog()
    closeReport()
    if _tracker is None:
        return
    _tracker.stop()
    _tracker = None


def checkNow():
    if _tracker is None:
        ui.message(_("Tracker not running"))
        return
    _tracker.checkNow()


class _AddDialog(wx.Dialog):
    def __init__(self, parent, onText, titleFor):
        super().__init__(parent, title=_("Add"))
        self._onText = onText
        self._titleFor = titleFor
        self._titleEdited = False
        self._finished = False
        mainSizer = wx.BoxSizer(wx.VERTICAL)
        label = wx.StaticText(self, label=_("URL:"))
        mainSizer.Add(label, 0, wx.ALL, 10)
        self.textCtrl = wx.TextCtrl(self, size=(420, -1), style=wx.TE_PROCESS_ENTER)
        mainSizer.Add(self.textCtrl, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        titleLabel = wx.StaticText(self, label=_("&Display name:"))
        mainSizer.Add(titleLabel, 0, wx.ALL, 10)
        self.titleCtrl = wx.TextCtrl(self, size=(420, -1), style=wx.TE_PROCESS_ENTER)
        mainSizer.Add(self.titleCtrl, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        btnSizer = wx.BoxSizer(wx.HORIZONTAL)
        okBtn = wx.Button(self, wx.ID_OK, _("&Add"))
        cancelBtn = wx.Button(self, wx.ID_CANCEL, _("&Cancel"))
        okBtn.Bind(wx.EVT_BUTTON, self._onOk)
        cancelBtn.Bind(wx.EVT_BUTTON, lambda evt: self._finish())
        btnSizer.Add(okBtn, 0, wx.ALL, 5)
        btnSizer.Add(cancelBtn, 0, wx.ALL, 5)
        mainSizer.Add(btnSizer, 0, wx.ALIGN_CENTER | wx.ALL, 8)
        self.textCtrl.Bind(wx.EVT_TEXT, self._onAddressChanged)
        self.textCtrl.Bind(wx.EVT_TEXT_ENTER, self._onOk)
        self.titleCtrl.Bind(wx.EVT_TEXT, self._onTitleChanged)
        self.titleCtrl.Bind(wx.EVT_TEXT_ENTER, self._onOk)
        self.Bind(wx.EVT_CLOSE, lambda evt: self._finish())
        self.Bind(wx.EVT_CHAR_HOOK, self._onCharHook)
        self.SetSizerAndFit(mainSizer)
        self.CentreOnScreen()
        self.textCtrl.SetFocus()

    def _onAddressChanged(self, event):
        """Fill the display name from the address until the user types one."""
        if self._titleEdited:
            return
        target = parseTarget(self.textCtrl.GetValue())
        self.titleCtrl.ChangeValue(self._titleFor(ownerOf(target)) if target else "")

    def _onTitleChanged(self, event):
        self._titleEdited = True

    def _onOk(self, event):
        target = parseTarget(self.textCtrl.GetValue())
        if target is None:
            ui.message(_("Not valid"))
            self.textCtrl.SetFocus()
            return
        title = self.titleCtrl.GetValue()
        self._finish()
        self._onText(target, title)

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


class _EditDialog(wx.Dialog):
    def __init__(self, parent, current, onText, title=None, prompt=None):
        super().__init__(parent, title=title or _("Edit"))
        self._onText = onText
        self._finished = False
        mainSizer = wx.BoxSizer(wx.VERTICAL)
        label = wx.StaticText(self, label=prompt or _("&Display name:"))
        mainSizer.Add(label, 0, wx.ALL, 10)
        self.textCtrl = wx.TextCtrl(self, size=(420, -1), style=wx.TE_PROCESS_ENTER)
        self.textCtrl.ChangeValue(current)
        mainSizer.Add(self.textCtrl, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        btnSizer = wx.BoxSizer(wx.HORIZONTAL)
        okBtn = wx.Button(self, wx.ID_OK, _("&Save"))
        cancelBtn = wx.Button(self, wx.ID_CANCEL, _("&Cancel"))
        okBtn.Bind(wx.EVT_BUTTON, self._onOk)
        cancelBtn.Bind(wx.EVT_BUTTON, lambda evt: self._finish())
        btnSizer.Add(okBtn, 0, wx.ALL, 5)
        btnSizer.Add(cancelBtn, 0, wx.ALL, 5)
        mainSizer.Add(btnSizer, 0, wx.ALIGN_CENTER | wx.ALL, 8)
        self.textCtrl.Bind(wx.EVT_TEXT_ENTER, self._onOk)
        self.Bind(wx.EVT_CLOSE, lambda evt: self._finish())
        self.Bind(wx.EVT_CHAR_HOOK, self._onCharHook)
        self.SetSizerAndFit(mainSizer)
        self.CentreOnScreen()
        self.textCtrl.SetFocus()
        self.textCtrl.SelectAll()

    def _onOk(self, event):
        title = self.textCtrl.GetValue()
        self._finish()
        self._onText(title)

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


def openGithubUrl(url):
    if not url.startswith("https://github.com/"):
        return False
    try:
        webbrowser.open(url)
    except OSError as error:
        log.error("GithubTracker: could not open the browser: %r" % (error,))
        ui.message(_("Could not open the browser"))
        return False
    return True


def copyUrlText(text):
    if text and api.copyToClip(text):
        ui.message(_("URL copied"))
    else:
        ui.message(_("Could not copy"))


_ARM_RE = re.compile(r"arm64|aarch64")
_X64_RE = re.compile(r"x86[_-]64|amd64|x64|win64")
_X86_RE = re.compile(r"win32|ia32|i[3-6]86|(?<![a-z0-9])x86(?![_-]?64)")
_WINDOWS_RE = re.compile(r"(?<![a-z])win(dows|32|64)?(?![a-z])")
_LINUX_RE = re.compile(r"linux|ubuntu|debian|appimage")
_MAC_RE = re.compile(r"macos|(?<![a-z])mac(?![a-z])|darwin|osx")


def platformOf(name):
    """The system and processor a file name states, such as Windows 64-bit; empty when the name says neither."""
    lowered = name.lower()
    parts = []
    if _WINDOWS_RE.search(lowered):
        parts.append("Windows")
    elif _LINUX_RE.search(lowered):
        parts.append("Linux")
    elif _MAC_RE.search(lowered):
        parts.append("macOS")
    if _ARM_RE.search(lowered):
        parts.append("ARM64")
    elif _X64_RE.search(lowered):
        parts.append(_("64-bit"))
    elif _X86_RE.search(lowered):
        parts.append(_("32-bit"))
    return " ".join(parts)


def assetLabel(asset):
    parts = [asset["name"]]
    if asset["size"]:
        parts.append(release_download.formatSize(asset["size"]))
    platform = platformOf(asset["name"])
    if platform:
        parts.append(platform)
    return ", ".join(parts)


def fillReleaseMenu(menu, repo, tag, assets, download, copyText, openUrl):
    """The download and link items of a release; download(asset, named), copyText(text) and openUrl(url) do the work."""
    repoPage = "https://github.com/" + repo
    if len(assets) == 1:
        asset = assets[0]
        label = _("&Download")
        if asset["size"]:
            label = _("&Download {size}").format(size=release_download.formatSize(asset["size"]))
        item = menu.Append(wx.ID_ANY, label)
        menu.Bind(wx.EVT_MENU, lambda evt: download(asset, False), item)
        item = menu.Append(wx.ID_ANY, _("Copy download &URL"))
        menu.Bind(wx.EVT_MENU, lambda evt: copyText(asset["url"]), item)
    elif assets:
        downloadMenu = wx.Menu()
        copyMenu = wx.Menu()
        for asset in assets:
            label = assetLabel(asset)
            item = downloadMenu.Append(wx.ID_ANY, label)
            downloadMenu.Bind(wx.EVT_MENU, lambda evt, asset=asset: download(asset, True), item)
            item = copyMenu.Append(wx.ID_ANY, label)
            copyMenu.Bind(wx.EVT_MENU, lambda evt, asset=asset: copyText(asset["url"]), item)
        menu.AppendSubMenu(downloadMenu, _("&Download"))
        menu.AppendSubMenu(copyMenu, _("Copy download &URL"))
    source = sourceZip(repo, tag)
    if source is not None:
        item = menu.Append(wx.ID_ANY, _("Download &source (zip)"))
        menu.Bind(wx.EVT_MENU, lambda evt: download(source, True), item)
    item = menu.Append(wx.ID_ANY, _("Open &repository"))
    menu.Bind(wx.EVT_MENU, lambda evt: openUrl(repoPage), item)
    item = menu.Append(wx.ID_ANY, _("Open releases &page"))
    menu.Bind(wx.EVT_MENU, lambda evt: openUrl(repoPage + "/releases"), item)
    item = menu.Append(wx.ID_ANY, _("Copy repository &link"))
    menu.Bind(wx.EVT_MENU, lambda evt: copyText(repoPage), item)


class Finder:
    """A find text: a regular expression when it looks like one and is safe, otherwise plain text."""

    def __init__(self, query):
        query = query.strip()
        self.rejected = False
        self._pattern = None
        self._text = query.casefold()
        if _REGEX_HINT.search(query):
            if regexGuard.isRiskyPattern(query):
                self.rejected = True
                return
            try:
                self._pattern = re.compile(query, re.IGNORECASE)
            except re.error:
                self._pattern = None

    @property
    def isRegex(self):
        return self._pattern is not None

    def matches(self, texts):
        if self._pattern is None:
            return any(self._text in text.casefold() for text in texts)
        return any(self._pattern.search(text[:FIND_TEXT_MAX]) is not None for text in texts)


class FindResult:
    """What a find text matched (developer and repository keys) and how the search ended."""

    def __init__(self, state=""):
        self.owners = set()
        self.repos = set()
        self.state = state


def _searchStopped(budget, isCancelled, result):
    if isCancelled is not None and isCancelled():
        result.state = "cancelled"
        return True
    if budget.exhausted:
        result.state = "stopped"
        return True
    return False


def computeFind(store, finder, favoritesOnly, isCancelled=None):
    """The developers and repositories a find text matches. A regular expression runs only here, off the main thread."""
    if finder.rejected:
        return FindResult("rejected")
    budget = regexGuard.TimeBudget(FIND_BUDGET_SECONDS)
    result = FindResult()
    for row in (row for row in store.owners(favoritesOnly) if row.kind == "developer"):
        if _searchStopped(budget, isCancelled, result):
            return result
        if finder.matches(store.ownerKeys(row.name)):
            result.owners.add(repoKey(row.name))
    for row in store.repoRows(ALL_OWNER, favoritesOnly):
        if _searchStopped(budget, isCancelled, result):
            return result
        developer = ownerOf(row.name)
        if finder.matches([row.name, shortName(row.name)]) or finder.matches([store.titleOf(developer), developer]):
            result.repos.add(repoKey(row.name))
    return result


def viewTitle(view):
    return _("Favorite tracker") if view == "favorite" else _("Release tracker")


def releaseRowText(release, isNew):
    text = release["tag"]
    if release["prerelease"]:
        text += " " + _("(pre-release)")
    if release["published"]:
        text += ", " + release["published"]
    if isNew:
        text += ", " + _("new")
    return text


def releaseDetailsText(release):
    head = release["tag"]
    if release["prerelease"]:
        head += " " + _("(pre-release)")
    if release["published"]:
        head += ", " + release["published"]
    return head + "\n" + (release["notes"] or _("No release notes"))


class TrackerDialog(wx.Dialog):
    def __init__(self, parent, tracker):
        super().__init__(parent, title=viewTitle(tracker.store.view), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._tracker = tracker
        self._view = tracker.store.view
        self._finished = False
        self._ownerRows = []
        self._repoRows = []
        self._releaseRows = []
        self._fileRows = []
        self._finder = None
        self._findTimer = None
        self._findResult = None
        self._findGeneration = 0
        self._findKeep = None
        self._findWatchdog = None
        self._closing = False
        self._lastFindMessage = None
        self._selectionTimer = None
        panel = wx.Panel(self)
        mainSizer = wx.BoxSizer(wx.VERTICAL)
        self._buildViewRow(panel, mainSizer)
        self._buildGroupRow(panel, mainSizer)
        self.ownerLabel = wx.StaticText(panel, label=_("Developers:"))
        mainSizer.Add(self.ownerLabel, 0, wx.LEFT | wx.TOP | wx.RIGHT, 10)
        self.ownerList = wx.ListBox(panel, style=wx.LB_EXTENDED, size=(560, 110))
        mainSizer.Add(self.ownerList, 0, wx.ALL | wx.EXPAND, 10)
        self.findLabel = wx.StaticText(panel, label=_("Find:"))
        mainSizer.Add(self.findLabel, 0, wx.LEFT | wx.RIGHT, 10)
        self.findCtrl = wx.TextCtrl(panel, size=(560, -1))
        mainSizer.Add(self.findCtrl, 0, wx.ALL | wx.EXPAND, 10)
        self.findLabel.Hide()
        self.findCtrl.Hide()
        self.findCtrl.Bind(wx.EVT_TEXT, self._onFindText)
        repoLabel = wx.StaticText(panel, label=_("Repositories:"))
        mainSizer.Add(repoLabel, 0, wx.LEFT | wx.RIGHT, 10)
        self.repoList = wx.ListBox(panel, style=wx.LB_SINGLE, size=(560, 170))
        mainSizer.Add(self.repoList, 1, wx.ALL | wx.EXPAND, 10)
        releaseLabel = wx.StaticText(panel, label=_("Releases:"))
        mainSizer.Add(releaseLabel, 0, wx.LEFT | wx.RIGHT, 10)
        self.releaseList = wx.ListBox(panel, style=wx.LB_SINGLE, size=(560, 100))
        mainSizer.Add(self.releaseList, 0, wx.ALL | wx.EXPAND, 10)
        fileLabel = wx.StaticText(panel, label=_("Files:"))
        mainSizer.Add(fileLabel, 0, wx.LEFT | wx.RIGHT, 10)
        self.fileList = wx.ListBox(panel, style=wx.LB_SINGLE, size=(560, 100))
        mainSizer.Add(self.fileList, 0, wx.ALL | wx.EXPAND, 10)
        self._activeList = self.ownerList
        self.ownerList.Bind(wx.EVT_LISTBOX, self._onOwnerChanged)
        self.repoList.Bind(wx.EVT_LISTBOX, self._onRepoChanged)
        self.releaseList.Bind(wx.EVT_LISTBOX, self._onReleaseChanged)
        for listBox in (self.ownerList, self.repoList, self.releaseList, self.fileList):
            listBox.Bind(wx.EVT_SET_FOCUS, self._onListFocus)
            listBox.Bind(wx.EVT_RIGHT_DOWN, self._onRightDown)
            listBox.Bind(wx.EVT_CONTEXT_MENU, self._onContextMenu)

        buttonRow = wx.BoxSizer(wx.HORIZONTAL)
        self._buttons = {}
        for key, label, handler in (
            ("add", _("&Add..."), self._onAdd),
            ("edit", _("&Edit..."), self._onEdit),
            ("move", _("Move to &group..."), lambda evt: self._showMoveMenu()),
            ("remove", _("&Remove"), self._onRemove),
            ("check", _("&Check now"), self._onCheck),
            ("details", _("&Details"), self._onDetails),
            ("open", _("&Open page"), self._onOpen),
            ("seen", _("Mark all &seen"), self._onMarkSeen),
        ):
            button = wx.Button(panel, label=label)
            button.Bind(wx.EVT_BUTTON, handler)
            buttonRow.Add(button, 0, wx.RIGHT, 6)
            self._buttons[key] = button
        mainSizer.Add(buttonRow, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        self._buildSettingsRows(panel, mainSizer, tracker)

        closeBtn = wx.Button(panel, label=_("Close"))
        closeBtn.Bind(wx.EVT_BUTTON, lambda evt: self._finish())
        mainSizer.Add(closeBtn, 0, wx.ALIGN_CENTER | wx.BOTTOM, 10)
        panel.SetSizer(mainSizer)
        frameSizer = wx.BoxSizer(wx.VERTICAL)
        frameSizer.Add(panel, 1, wx.EXPAND)
        self.SetSizerAndFit(frameSizer)
        self.Bind(wx.EVT_CLOSE, lambda evt: self._finish())
        self.Bind(wx.EVT_CHAR_HOOK, self._onCharHook)
        self.CentreOnScreen()
        self._applyViewLayout()
        self.refresh(keepOwner=tracker.store.lastOwner or None)
        self.focusFirstList()
        first = self._ownerRows[0].text if self._ownerRows else "none"
        log.info("GithubTracker: dialog opened, %d developers, first: %s" % (len(self._ownerRows), first))

    def _buildViewRow(self, panel, mainSizer):
        """The choice between the two pages; Ctrl+Tab switches too."""
        viewRow = wx.BoxSizer(wx.HORIZONTAL)
        viewLabelCtrl = wx.StaticText(panel, label=_("&View:"))
        self.viewChoice = wx.Choice(panel, choices=[viewTitle(view) for view in VIEWS])
        self.viewChoice.SetSelection(VIEWS.index(self._view))
        self.viewChoice.Bind(wx.EVT_CHOICE, self._onViewChoice)
        viewRow.Add(viewLabelCtrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        viewRow.Add(self.viewChoice, 0)
        mainSizer.Add(viewRow, 0, wx.LEFT | wx.TOP | wx.RIGHT, 10)

    def _buildGroupRow(self, panel, mainSizer):
        """The developer group that the Developers and Repositories lists show."""
        groupRow = wx.BoxSizer(wx.HORIZONTAL)
        self.groupLabel = wx.StaticText(panel, label=_("Show grou&p:"))
        self.groupChoice = wx.Choice(panel, size=(240, -1))
        self.groupChoice.Bind(wx.EVT_CHOICE, self._onGroupChoice)
        self.groupChoice.Bind(wx.EVT_CONTEXT_MENU, self._onGroupMenu)
        self._fillGroups()
        groupRow.Add(self.groupLabel, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        groupRow.Add(self.groupChoice, 0)
        mainSizer.Add(groupRow, 0, wx.LEFT | wx.TOP | wx.RIGHT, 10)

    def _fillGroups(self):
        store = self._tracker.store
        names = store.groupNames
        self._groupValues = [ALL_GROUPS] + names + [NO_GROUP]
        self.groupChoice.Set([_("All groups")] + names + [_("No group")])
        self.groupChoice.SetSelection(self._groupValues.index(store.shownGroup))

    def _onGroupChoice(self, event):
        index = self.groupChoice.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self._groupValues):
            return
        self._tracker.store.setShownGroup(self._groupValues[index])
        self._save()
        self.refresh(keepOwner=ALL_OWNER)

    def _onGroupMenu(self, event):
        menu = wx.Menu()
        self._addGroupItems(menu)
        self.groupChoice.PopupMenu(menu)
        menu.Destroy()

    def _addGroupItems(self, menu):
        """New group, and rename or delete for the group that the Group box shows."""
        item = menu.Append(wx.ID_ANY, _("Ne&w group..."))
        menu.Bind(wx.EVT_MENU, lambda evt: self._askNewGroup(None), item)
        group = self._tracker.store.shownGroup
        if group in (ALL_GROUPS, NO_GROUP):
            return
        item = menu.Append(wx.ID_ANY, _("&Rename group..."))
        menu.Bind(wx.EVT_MENU, lambda evt: self._askRenameGroup(group), item)
        item = menu.Append(wx.ID_ANY, _("Dele&te group"))
        menu.Bind(wx.EVT_MENU, lambda evt: self._deleteGroup(group), item)

    def _buildMoveMenu(self, owners):
        """The groups to move the developers to. One developer shows its present group as checked."""
        store = self._tracker.store
        current = store.groupOf(owners[0])
        menu = wx.Menu()
        for group, label in [(name, name.replace("&", "&&")) for name in store.groupNames] + [("", _("No group"))]:
            if len(owners) == 1:
                item = menu.AppendRadioItem(wx.ID_ANY, label)
                item.Check(group == current)
            else:
                item = menu.Append(wx.ID_ANY, label)
            menu.Bind(wx.EVT_MENU, lambda evt, group=group: self._moveToGroup(owners, group), item)
        menu.AppendSeparator()
        item = menu.Append(wx.ID_ANY, _("Ne&w group..."))
        menu.Bind(wx.EVT_MENU, lambda evt: self._askNewGroup(owners), item)
        return menu

    def _addMoveMenu(self, menu, owners):
        menu.AppendSubMenu(self._buildMoveMenu(owners), _("Move to &group"))

    def _showMoveMenu(self):
        """Alt+G: the group menu for the selected developers, without the context menu."""
        if self._view == "favorite":
            ui.message(_("Move in Release tracker"))
            return
        owners = self._selectedDevelopers()
        if not owners:
            ui.message(_("Choose a developer"))
            return
        menu = self._buildMoveMenu(owners)
        self.ownerList.SetFocus()
        self.ownerList.PopupMenu(menu, wx.Point(20, 20))
        menu.Destroy()

    def _announceMove(self, owners, group):
        label = group or _("No group")
        if len(owners) == 1:
            message = _("Moved {name} to {group}").format(name=self._tracker.store.titleOf(owners[0]), group=label)
        else:
            message = _("Moved {count} developers to {group}").format(count=len(owners), group=label)
        ui.message(message)

    def _moveToGroup(self, owners, group):
        for owner in owners:
            self._tracker.store.setGroup(owner, group)
        self._save()
        self.refresh()
        self._announceMove(owners, group)

    def _askName(self, current, title, onText):
        dialog = _EditDialog(self, current, onText, title=title, prompt=_("Group &name:"))
        gui.mainFrame.prePopup()
        dialog.Show()
        dialog.Raise()
        floatingMenu.raiseDialogToFront(dialog)

    def _askNewGroup(self, owners):
        """A new group, with the developers moved into it when some are given."""
        self._askName("", _("New group"), lambda name: self._createGroup(name, owners))

    def _createGroup(self, name, owners):
        store = self._tracker.store
        group = store.addGroup(name)
        if group is None and owners:
            group = store.findGroup(name)
        if group is None:
            ui.message(_("Name already used") if cleanGroupName(name) else _("Enter a name"))
            return
        if owners:
            self._fillGroups()
            self._moveToGroup(owners, group)
            return
        store.setShownGroup(group)
        self._save()
        self._fillGroups()
        self.refresh(keepOwner=ALL_OWNER)
        ui.message(_("Added group {name}").format(name=group))

    def _askRenameGroup(self, group):
        self._askName(group, _("Rename group"), lambda name: self._renameGroup(group, name))

    def _renameGroup(self, group, name):
        renamed = self._tracker.store.renameGroup(group, name)
        if renamed is None:
            ui.message(_("Name already used") if cleanGroupName(name) else _("Enter a name"))
            return
        self._save()
        self._fillGroups()
        self.refresh()
        ui.message(_("Renamed to {name}").format(name=renamed))

    def _deleteGroup(self, group):
        self._tracker.store.deleteGroup(group)
        self._save()
        self._fillGroups()
        self.refresh(keepOwner=ALL_OWNER)
        ui.message(_("Deleted group {name}").format(name=group))

    def _deleteShownGroup(self):
        group = self._tracker.store.shownGroup
        if group in (ALL_GROUPS, NO_GROUP):
            ui.message(_("Choose a group"))
            return
        self._deleteGroup(group)

    def _onViewChoice(self, event):
        self._setView(VIEWS[self.viewChoice.GetSelection()], False)

    def _setView(self, view, announce):
        """Show the Release tracker or the Favorite tracker page and remember the choice."""
        if view == self._view or view not in VIEWS:
            return
        hadOwnerFocus = self.FindFocus() is self.ownerList
        self._view = view
        self._tracker.store.setView(view)
        self.SetTitle(viewTitle(view))
        self.viewChoice.SetSelection(VIEWS.index(view))
        self._applyViewLayout()
        self.refresh()
        if view == "favorite" and hadOwnerFocus:
            self.repoList.SetFocus()
        self._save()
        if announce:
            ui.message(self._viewSummary())

    def _applyViewLayout(self):
        """The Favorite page has no Developers list, no Add and no Edit: stars are set on the Release tracker page."""
        favorite = self._view == "favorite"
        for control in (
            self.groupLabel, self.groupChoice, self.ownerLabel, self.ownerList,
            self._buttons["add"], self._buttons["edit"], self._buttons["move"],
        ):
            control.Show(not favorite)
        self._buttons["remove"].SetLabel(_("&Remove favorite") if favorite else _("&Remove"))
        self._activeList = self.repoList if favorite else self.ownerList
        self.ownerList.GetParent().Layout()

    def focusFirstList(self):
        """The Developers list, or the Repositories list on the Favorite page, which has no Developers list."""
        (self.repoList if self._view == "favorite" else self.ownerList).SetFocus()

    def _viewSummary(self):
        favorite = self._view == "favorite"
        count = len(self._tracker.store.repoRows(ALL_OWNER, favorite))
        title = viewTitle(self._view)
        if favorite and not count:
            return _("{title}, no favorites").format(title=title)
        if favorite:
            return _("{title}, {count} favorites").format(title=title, count=count)
        return _("{title}, {count} repositories").format(title=title, count=count)

    def _toggleFavorite(self):
        """Star or un-star the selected repository."""
        repo = self._selectedRepo()
        if repo is None:
            ui.message(_("Choose a repository"))
            return
        store = self._tracker.store
        if store.isFavorite(repo.name):
            store.removeFavorite(repo.name)
            message = _("Removed {name} from favorites")
        else:
            store.addFavorite(repo.name)
            message = _("Added {name} to favorites")
        self._save()
        self.refresh()
        ui.message(message.format(name=shortName(repo.name)))

    def _removeFavorites(self, row):
        """Remove on the Favorite tracker page only un-stars; the developer and repository stay tracked."""
        store = self._tracker.store
        if row.kind == "developer":
            count = store.removeFavoritesOf(row.name)
            message = _("Removed {count} favorites of {name}").format(count=count, name=store.titleOf(row.name))
        else:
            store.removeFavorite(row.name)
            message = _("Removed {name} from favorites").format(name=shortName(row.name))
        self._save()
        self.refresh()
        ui.message(message)
        self._activeList.SetFocus()

    def _buildSettingsRows(self, panel, mainSizer, tracker):
        """The check interval, alert, download folder and token rows."""
        optionRow = wx.BoxSizer(wx.HORIZONTAL)
        intervalLabelCtrl = wx.StaticText(panel, label=_("Chec&k every:"))
        self.intervalChoice = wx.Choice(panel, choices=[intervalLabel(minutes) for minutes in INTERVAL_MINUTES])
        self.intervalChoice.SetSelection(INTERVAL_MINUTES.index(tracker.store.interval))
        self.intervalChoice.Bind(wx.EVT_CHOICE, self._onInterval)
        alertLabelCtrl = wx.StaticText(panel, label=_("&Notify:"))
        self.alertChoice = wx.Choice(panel, choices=[alertLabel(mode) for mode in ALERT_MODES])
        self.alertChoice.SetSelection(ALERT_MODES.index(tracker.store.alert))
        self.alertChoice.Bind(wx.EVT_CHOICE, self._onAlert)
        optionRow.Add(intervalLabelCtrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        optionRow.Add(self.intervalChoice, 0, wx.RIGHT, 16)
        optionRow.Add(alertLabelCtrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        optionRow.Add(self.alertChoice, 0)
        mainSizer.Add(optionRow, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        folderRow = wx.BoxSizer(wx.HORIZONTAL)
        folderLabelCtrl = wx.StaticText(panel, label=_("Download &folder:"))
        self.folderCtrl = wx.TextCtrl(panel, size=(300, -1))
        self.folderCtrl.ChangeValue(tracker.store.downloadFolder)
        self.folderCtrl.Bind(wx.EVT_KILL_FOCUS, self._onFolderKillFocus)
        browseBtn = wx.Button(panel, label=_("&Browse..."))
        browseBtn.Bind(wx.EVT_BUTTON, self._onBrowse)
        folderRow.Add(folderLabelCtrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        folderRow.Add(self.folderCtrl, 1, wx.RIGHT, 6)
        folderRow.Add(browseBtn, 0)
        mainSizer.Add(folderRow, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        tokenRow = wx.BoxSizer(wx.HORIZONTAL)
        tokenLabelCtrl = wx.StaticText(panel, label=_("&Token:"))
        self.tokenCtrl = wx.TextCtrl(panel, size=(300, -1), style=wx.TE_PASSWORD)
        self.tokenCtrl.ChangeValue(tracker.store.token)
        self.tokenCtrl.Bind(wx.EVT_KILL_FOCUS, self._onTokenKillFocus)
        tokenRow.Add(tokenLabelCtrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        tokenRow.Add(self.tokenCtrl, 1)
        mainSizer.Add(tokenRow, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

    def refresh(self, keepOwner=None):
        """Rebuild the lists from the stored data. A regular expression is searched first on a worker thread."""
        finder = self._finder
        if finder is not None and finder.isRegex and not finder.rejected:
            self._startFind(keepOwner)
            return
        self._findResult = computeFind(self._tracker.store, finder, self._view == "favorite") if finder else None
        self._render(keepOwner)

    def _render(self, keepOwner=None):
        """Show the lists, keeping the selected developer and repository."""
        owner = self._selectedOwner()
        keepName = keepOwner or (owner.name if owner else None)
        previousIndex = self._ownerCaret()
        keepNames = set()
        if keepOwner is None:
            keepNames = {
                repoKey(self._ownerRows[index].name)
                for index in self.ownerList.GetSelections() if index < len(self._ownerRows)
            }
        self._ownerRows = self._filteredOwners()
        self.ownerList.Set([row.text for row in self._ownerRows])
        if self._ownerRows:
            index = 0
            if self._finder is not None:
                index = next((place for place, row in enumerate(self._ownerRows) if row.kind == "developer"), 0)
            elif previousIndex != wx.NOT_FOUND:
                # A selected row that left the list hands the focus to the row now in its place
                index = min(previousIndex, len(self._ownerRows) - 1)
            for position, row in enumerate(self._ownerRows):
                if keepName and repoKey(row.name) == repoKey(keepName):
                    index = position
                    break
            selected = [place for place, row in enumerate(self._ownerRows) if repoKey(row.name) in keepNames]
            if index not in selected:
                selected = [index]
            self._selectOwnerRows(selected, index)
        self._fillRepos()
        self._tracker.store.markShown(shownGroupOnly=self._view == "release")
        self._announceFind()

    def _startFind(self, keepOwner):
        """A slow pattern cannot freeze NVDA: the search runs on a thread and the dialog waits a limited time."""
        self._findGeneration += 1
        generation = self._findGeneration
        self._findKeep = keepOwner
        self._stopWatchdog()
        self._findWatchdog = wx.CallLater(FIND_WORKER_TIMEOUT_MS, self._onFindTimeout, generation)
        threading.Thread(
            target=self._findWorker, args=(generation, self._finder, self._view == "favorite"),
            name="GithubTrackerFind", daemon=True,
        ).start()

    def _findWorker(self, generation, finder, favoritesOnly):
        result = computeFind(self._tracker.store, finder, favoritesOnly, lambda: generation != self._findGeneration)
        wx.CallAfter(self._onFindDone, generation, result)

    def _onFindDone(self, generation, result):
        if self._closing or generation != self._findGeneration:
            return
        self._stopWatchdog()
        self._findResult = result
        self._render(self._findKeep)

    def _onFindTimeout(self, generation):
        self._findWatchdog = None
        if self._closing or generation != self._findGeneration:
            return
        self._findGeneration += 1
        self._findResult = FindResult("stopped")
        self._render(self._findKeep)

    def _stopWatchdog(self):
        if self._findWatchdog is not None:
            self._findWatchdog.Stop()
            self._findWatchdog = None

    def _filteredOwners(self):
        """The All row (always first) and the developers the find text matches."""
        rows = self._tracker.store.owners(self._view == "favorite")
        if self._view == "favorite":
            return rows[:1]
        if self._finder is None or self._findResult is None:
            return rows
        return [row for row in rows if row.kind != "developer" or repoKey(row.name) in self._findResult.owners]

    def _filterRepoRows(self, rows):
        """With a find text, only the repositories found: their own name matches, or their developer's name does."""
        if self._finder is None or self._findResult is None:
            return rows
        return [row for row in rows if repoKey(row.name) in self._findResult.repos]

    def _showFind(self):
        self.findLabel.Show()
        self.findCtrl.Show()
        self.findCtrl.GetParent().Layout()
        self.findCtrl.SetFocus()
        self.findCtrl.SelectAll()

    def _hideFind(self):
        self._stopFindTimer()
        self.findCtrl.ChangeValue("")
        self._finder = None
        self._findResult = None
        self._findGeneration += 1
        self._stopWatchdog()
        self.findLabel.Hide()
        self.findCtrl.Hide()
        self.findCtrl.GetParent().Layout()
        self.refresh()
        self.focusFirstList()

    def _onFindText(self, event):
        """Typing restarts a short wait; the search itself runs once typing pauses."""
        text = self.findCtrl.GetValue()
        self._finder = Finder(text) if text.strip() else None
        self._stopFindTimer()
        self._findTimer = wx.CallLater(FIND_DEBOUNCE_MS, self._applyFind)

    def _applyFind(self):
        self._findTimer = None
        self.refresh(keepOwner=ALL_OWNER)

    def _announceFind(self):
        """Speak the outcome of the search when it differs from the last one spoken (the wording of FindManager)."""
        result = self._findResult
        if self._finder is None or result is None:
            self._lastFindMessage = None
            return
        count = len(result.repos)
        if result.state == "rejected":
            message = _("Pattern rejected")
        elif result.state == "stopped":
            message = _("Time limit, {count} matches so far").format(count=count)
        elif count == 0:
            message = _("No matches")
        else:
            message = _("{count} matches").format(count=count)
        if message != self._lastFindMessage:
            self._lastFindMessage = message
            ui.message(message)

    def _focusResults(self):
        """Move from the find field to the repositories found, or to the developers when none were found."""
        if self._repoRows:
            self.repoList.SetFocus()
        else:
            self.focusFirstList()

    def _stopFindTimer(self):
        if self._findTimer is not None:
            self._findTimer.Stop()
            self._findTimer = None

    def _fillRepos(self):
        previous = self._selectedRepo()
        keepName = previous.name if previous else None
        owner = self._selectedOwner()
        self._repoRows = self._filterRepoRows(self._tracker.store.repoRows(owner.name, self._view == "favorite")) if owner else []
        self.repoList.Set([row.text for row in self._repoRows])
        if self._repoRows:
            index = 0
            for position, row in enumerate(self._repoRows):
                if keepName and repoKey(row.name) == repoKey(keepName):
                    index = position
                    break
            self.repoList.SetSelection(index)
        self._fillReleases()

    def _fillReleases(self):
        """The recent releases of the selected repository, newest first, each with its own tag."""
        previous = self._selectedRelease()
        keepId = previous["id"] if previous else None
        repo = self._selectedRepo()
        store = self._tracker.store
        self._releaseRows = store.recentOf(repo.name) if repo else []
        newIds = store.unseenReleaseIds(repo.name) if repo else set()
        self.releaseList.Set([releaseRowText(release, release["id"] in newIds) for release in self._releaseRows])
        if self._releaseRows:
            index = 0
            for position, release in enumerate(self._releaseRows):
                if keepId is not None and release["id"] == keepId:
                    index = position
                    break
            self.releaseList.SetSelection(index)
        self._fillFiles()

    def _fillFiles(self):
        """The files of the selected release: every uploaded .zip or add-on package, then the source code zip of its tag."""
        previous = self._selectedFile()
        keepUrl = previous["url"] if previous else None
        repo = self._selectedRepo()
        release = self._selectedRelease()
        self._fileRows = []
        texts = []
        if repo is not None and release is not None:
            for asset in release["assets"]:
                self._fileRows.append(asset)
                texts.append(assetLabel(asset))
            source = sourceZip(repo.name, release["tag"])
            if source is not None:
                self._fileRows.append(source)
                texts.append(_("{name}, source code").format(name=source["name"]))
        self.fileList.Set(texts)
        if not self._fileRows:
            return
        index = 0
        for position, asset in enumerate(self._fileRows):
            if keepUrl is not None and asset["url"] == keepUrl:
                index = position
                break
        self.fileList.SetSelection(index)

    def _selectedFile(self):
        index = self.fileList.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self._fileRows):
            return None
        return self._fileRows[index]

    def _selectedRelease(self):
        index = self.releaseList.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self._releaseRows):
            return None
        return self._releaseRows[index]

    def _ownerCaret(self):
        """The focused row of the Developers list, or the first selected one when the focus is on no selected row."""
        selected = list(self.ownerList.GetSelections())
        if not selected:
            return wx.NOT_FOUND
        caret = ctypes.windll.user32.SendMessageW(self.ownerList.GetHandle(), LB_GETCARETINDEX, 0, 0)
        return caret if caret in selected else selected[0]

    def _selectOwnerRows(self, indexes, caret):
        # Sent directly: the wx selection calls are not reliable on a list with Shift selection
        send = ctypes.windll.user32.SendMessageW
        handle = self.ownerList.GetHandle()
        send(handle, LB_SETSEL, 0, -1)
        for index in indexes:
            send(handle, LB_SETSEL, 1, index)
        send(handle, LB_SETANCHORINDEX, caret, 0)
        send(handle, LB_SETCARETINDEX, caret, 0)

    def _selectedDevelopers(self):
        """The names of every developer selected in the Developers list; the All and New releases rows do not count."""
        return [
            self._ownerRows[index].name for index in self.ownerList.GetSelections()
            if index < len(self._ownerRows) and self._ownerRows[index].kind == "developer"
        ]

    def _hasManySelected(self):
        return self._activeList is self.ownerList and len(self.ownerList.GetSelections()) > 1

    def _selectedOwner(self):
        index = self._ownerCaret()
        if index == wx.NOT_FOUND or index >= len(self._ownerRows):
            return None
        return self._ownerRows[index]

    def _selectedRepo(self):
        index = self.repoList.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self._repoRows):
            return None
        return self._repoRows[index]

    def _current(self):
        """The row of the list that had the focus last: a repository or, otherwise, a developer."""
        if self._activeList in (self.repoList, self.releaseList, self.fileList) and self._selectedRepo() is not None:
            return self._selectedRepo()
        return self._selectedOwner()

    def _onOwnerChanged(self, event):
        self._fillRepos()
        self._queueSelectionSpeech()

    def _stopSelectionTimer(self):
        if self._selectionTimer is not None:
            self._selectionTimer.Stop()
            self._selectionTimer = None

    def _queueSelectionSpeech(self):
        self._stopSelectionTimer()
        if len(self.ownerList.GetSelections()) > 1:
            self._selectionTimer = wx.CallLater(SELECTION_SPEECH_MS, self._speakSelection)

    def _speakSelection(self):
        self._selectionTimer = None
        if not self._closing:
            ui.message(_("{count} selected").format(count=len(self._selectedDevelopers())))

    def _selectAllDevelopers(self):
        indexes = [place for place, row in enumerate(self._ownerRows) if row.kind == "developer"]
        if not indexes:
            ui.message(_("No developers"))
            return
        caret = self._ownerCaret()
        self._selectOwnerRows(indexes, caret if caret in indexes else indexes[0])
        self._fillRepos()
        self._stopSelectionTimer()
        self._selectionTimer = wx.CallLater(SELECTION_SPEECH_MS, self._speakSelection)

    def _onRepoChanged(self, event):
        self._fillReleases()

    def _onReleaseChanged(self, event):
        self._fillFiles()

    def _onListFocus(self, event):
        self._activeList = event.GetEventObject()
        event.Skip()

    def _save(self):
        try:
            self._tracker.store.save()
        except OSError:
            log.warning("GithubTracker: could not save the stored data", exc_info=True)

    def _onAdd(self, event):
        if self._view == "favorite":
            ui.message(_("Add in Release tracker"))
            return
        dialog = _AddDialog(self, self._addTarget, self._tracker.store.titleOf)
        gui.mainFrame.prePopup()
        dialog.Show()
        dialog.Raise()
        floatingMenu.raiseDialogToFront(dialog)

    def _addTarget(self, target, title):
        store = self._tracker.store
        known = any(repoKey(ownerOf(item)) == repoKey(ownerOf(target)) for item in store.targets)
        state = self._tracker.applyTarget(target, title)
        owner = ownerOf(target)
        if state == "added" and not known and store.shownGroup not in (ALL_GROUPS, NO_GROUP):
            store.setGroup(owner, store.shownGroup)
        if state != "invalid" and not store.isShown(owner):
            store.setShownGroup(ALL_GROUPS)
            self._fillGroups()
        self._save()
        self.refresh(keepOwner=ownerOf(target))
        if state == "same":
            ui.message(_("{name} already added").format(name=target))
            return
        if isDeveloper(target):
            ui.message(_("Added {name}, all repositories").format(name=target))
        elif known:
            ui.message(_("Added {name} to {developer}").format(name=target, developer=store.titleOf(ownerOf(target))))
        else:
            ui.message(_("Added {name}, repository only").format(name=target))
        self._tracker.checkAdded(target)

    def _onEdit(self, event):
        if len(self.ownerList.GetSelections()) > 1:
            ui.message(_("Select one developer"))
            return
        owner = self._selectedOwner()
        if owner is None:
            return
        if owner.kind in ("all", "new"):
            ui.message(_("Choose a developer"))
            return
        dialog = _EditDialog(self, self._tracker.store.titleOf(owner.name), lambda title: self._saveTitle(owner.name, title))
        gui.mainFrame.prePopup()
        dialog.Show()
        dialog.Raise()
        floatingMenu.raiseDialogToFront(dialog)

    def _saveTitle(self, owner, title):
        if self._tracker.store.setTitle(owner, title):
            self._save()
            ui.message(_("Display name updated"))
        self.refresh(keepOwner=owner)

    def _onRemove(self, event):
        if self._hasManySelected():
            ui.message(_("Select one developer"))
            return
        row = self._current()
        if row is None:
            return
        if row.kind in ("all", "new"):
            ui.message(_("Cannot remove this row"))
            return
        if self._view == "favorite":
            self._removeFavorites(row)
            return
        if row.kind == "developer":
            self._tracker.store.removeOwner(row.name)
            label = self._tracker.store.titleOf(row.name)
        else:
            if row.target is None:
                ui.message(_("Remove the developer instead"))
                return
            self._tracker.store.removeTarget(row.target)
            label = shortName(row.name)
        self._save()
        self.refresh()
        ui.message(_("Removed {name}").format(name=label))
        self._activeList.SetFocus()

    def _onCheck(self, event):
        self._tracker.checkNow()

    def _onDetails(self, event):
        row = self._current()
        if row is None:
            return
        if row.kind in ("developer", "all", "new"):
            lines = [item.text for item in self._repoRows]
            body = "\n".join(lines) if lines else _("No repositories yet")
            title = {"all": _("All"), "new": _("New releases")}.get(row.kind) or self._tracker.store.titleOf(row.name)
            dialogs.showReport(title, body)
            return
        if self._activeList in (self.releaseList, self.fileList) and self._selectedRelease() is not None:
            dialogs.showReport(shortName(row.name), releaseDetailsText(self._selectedRelease()))
            self._tracker.store.markSeen(row.name)
            self.refresh()
            return
        releases = self._tracker.store.recentOf(row.name)
        if not releases:
            ui.message(_("No releases yet"))
            return
        lines = []
        for release in releases:
            head = release["tag"]
            if release["prerelease"]:
                head += " " + _("(pre-release)")
            if release["published"]:
                head += ", " + release["published"]
            lines.append(head)
            if release["notes"]:
                lines.append(release["notes"])
            lines.append("")
        dialogs.showReport(shortName(row.name), "\n".join(lines))
        self._tracker.store.markSeen(row.name)
        self.refresh()

    def _openUrl(self, url):
        return openGithubUrl(url)

    def _copyText(self, text):
        copyUrlText(text)

    def _onOpen(self, event):
        row = self._current()
        if row is None:
            return
        if row.kind in ("all", "new"):
            ui.message(_("Choose an item"))
            return
        if row.kind == "developer":
            self._openUrl("https://github.com/" + row.name)
            return
        shown = self._selectedRelease() if self._activeList in (self.releaseList, self.fileList) else None
        if shown is None:
            shown = latestOf(self._tracker.store.recentOf(row.name))
        url = shown["url"] if shown and shown["url"] else "https://github.com/%s/releases" % row.name
        if self._openUrl(url):
            self._tracker.store.markSeen(row.name)
            self.refresh()

    def _onRightDown(self, event):
        """A right click selects the row under the pointer so the menu is about that row."""
        listBox = event.GetEventObject()
        index = listBox.HitTest(event.GetPosition())
        if index != wx.NOT_FOUND:
            if listBox is self.ownerList:
                # A right click inside a multiple selection keeps it
                if not listBox.IsSelected(index):
                    self._selectOwnerRows([index], index)
                    self._fillRepos()
                event.Skip()
                return
            listBox.SetSelection(index)
            if listBox is self.repoList:
                self._fillReleases()
            elif listBox is self.releaseList:
                self._fillFiles()
        event.Skip()

    def _onContextMenu(self, event):
        listBox = event.GetEventObject()
        self._activeList = listBox
        row = self._current()
        if row is None:
            return
        menu = wx.Menu()
        favorite = self._view == "favorite"
        if self._hasManySelected():
            owners = self._selectedDevelopers()
            if owners:
                self._addMoveMenu(menu, owners)
        elif row.kind in ("all", "new"):
            if not favorite:
                self._addMenuItem(menu)
                self._addGroupItems(menu)
        elif row.kind == "developer":
            page = "https://github.com/" + row.name
            if not favorite:
                self._addMenuItem(menu)
            item = menu.Append(wx.ID_ANY, _("&Edit..."))
            menu.Bind(wx.EVT_MENU, lambda evt: self._onEdit(None), item)
            if not favorite:
                self._addMoveMenu(menu, [row.name])
            item = menu.Append(wx.ID_ANY, _("&Delete favorites") if favorite else _("&Delete"))
            menu.Bind(wx.EVT_MENU, lambda evt: self._onRemove(None), item)
            self._addMuteItem(menu, row.name)
            item = menu.Append(wx.ID_ANY, _("&Open page"))
            menu.Bind(wx.EVT_MENU, lambda evt: self._openUrl(page), item)
            item = menu.Append(wx.ID_ANY, _("Copy &URL"))
            menu.Bind(wx.EVT_MENU, lambda evt: self._copyText(page), item)
        elif listBox is self.fileList:
            self._fillFileMenu(menu)
        elif listBox is self.releaseList:
            self._fillReleaseItemMenu(menu, row)
        else:
            self._fillRepoMenu(menu, row)
        if not menu.GetMenuItemCount():
            menu.Destroy()
            return
        position = event.GetPosition()
        if position == wx.DefaultPosition:
            position = wx.Point(20, 20)
        else:
            position = listBox.ScreenToClient(position)
        listBox.PopupMenu(menu, position)
        menu.Destroy()

    def _addMuteItem(self, menu, name):
        label = _("Unmute &notifications") if self._tracker.store.isMuted(name) else _("Mute &notifications")
        item = menu.Append(wx.ID_ANY, label)
        menu.Bind(wx.EVT_MENU, lambda evt: self._toggleMute(), item)

    def _toggleMute(self):
        """Mute or unmute the alerts of the selected developer or repository; its releases are still tracked."""
        row = self._current()
        if row is None or row.kind in ("all", "new"):
            return
        store = self._tracker.store
        muted = not store.isMuted(row.name)
        store.setMuted(row.name, muted)
        self._save()
        self.refresh()
        name = store.titleOf(row.name) if row.kind == "developer" else shortName(row.name)
        ui.message((_("Muted {name}") if muted else _("Unmuted {name}")).format(name=name))

    def _addMenuItem(self, menu):
        item = menu.Append(wx.ID_ANY, _("&Add..."))
        menu.Bind(wx.EVT_MENU, lambda evt: self._onAdd(None), item)

    def _fillRepoMenu(self, menu, row):
        starred = self._tracker.store.isFavorite(row.name)
        item = menu.Append(wx.ID_ANY, _("Remove from &favorites") if starred else _("Add to &favorites"))
        menu.Bind(wx.EVT_MENU, lambda evt: self._toggleFavorite(), item)
        self._addMuteItem(menu, row.name)
        latest = latestOf(self._tracker.store.recentOf(row.name))
        fillReleaseMenu(
            menu, row.name, latest["tag"] if latest else "", self._tracker.store.latestAssets(row.name),
            lambda asset, named: self._download(row, asset, named), self._copyText, self._openUrl,
        )
        self._addFormatMenu(menu)

    def _addFormatMenu(self, menu):
        """Choose how the list names its entries; it matters where owners are mixed (All and the Favorite page)."""
        owner = self._selectedOwner()
        if owner is None or owner.kind not in ("all", "new"):
            return
        current = self._tracker.store.repoFormat
        submenu = wx.Menu()
        for repoFormat, label in (("full", _("&Developers and Repository")), ("short", _("&Repository only"))):
            item = submenu.AppendRadioItem(wx.ID_ANY, label)
            item.Check(repoFormat == current)
            submenu.Bind(wx.EVT_MENU, lambda evt, repoFormat=repoFormat: self._setRepoFormat(repoFormat), item)
        menu.AppendSubMenu(submenu, _("Display for&mat"))

    def _setRepoFormat(self, repoFormat):
        self._tracker.store.setRepoFormat(repoFormat)
        self._save()
        self.refresh()
        name = _("Developers and Repository") if repoFormat == "full" else _("Repository only")
        ui.message(_("Display format: {format}").format(format=name))

    def _fillReleaseItemMenu(self, menu, row):
        """The menu of one release in the Releases list: its own files, source zip and links."""
        release = self._selectedRelease()
        if release is None:
            return
        if release["url"]:
            item = menu.Append(wx.ID_ANY, _("Open &release page"))
            menu.Bind(wx.EVT_MENU, lambda evt: self._openUrl(release["url"]), item)
        fillReleaseMenu(
            menu, row.name, release["tag"], release["assets"],
            lambda asset, named: self._downloadRelease(row.name, release, asset, named), self._copyText, self._openUrl,
        )

    def _fillFileMenu(self, menu):
        asset = self._selectedFile()
        if asset is None:
            return
        item = menu.Append(wx.ID_ANY, _("&Download"))
        menu.Bind(wx.EVT_MENU, lambda evt: self._downloadFile(asset), item)
        item = menu.Append(wx.ID_ANY, _("Copy download &URL"))
        menu.Bind(wx.EVT_MENU, lambda evt: self._copyText(asset["url"]), item)

    def _downloadFile(self, asset):
        release_download.beginDownload(asset["name"], asset, self._tracker.store.downloadFolder)

    def _downloadRelease(self, repo, release, asset, named):
        label = asset["name"] if named else "%s %s" % (shortName(repo), release["tag"])
        release_download.beginDownload(label, asset, self._tracker.store.downloadFolder)

    def _download(self, row, asset, named):
        """named: the release has several files, so the file name tells which one is downloaded."""
        latest = latestOf(self._tracker.store.recentOf(row.name))
        label = asset["name"] if named else shortName(row.name)
        if latest and not named:
            label += " " + latest["tag"]
        release_download.beginDownload(label, asset, self._tracker.store.downloadFolder)

    def _onMarkSeen(self, event):
        self._tracker.store.markSeen()
        self.refresh()
        ui.message(_("All seen"))

    def _onInterval(self, event):
        self._tracker.store.setInterval(INTERVAL_MINUTES[self.intervalChoice.GetSelection()])
        self._save()
        self._tracker.reschedule()

    def _onAlert(self, event):
        self._tracker.store.setAlert(ALERT_MODES[self.alertChoice.GetSelection()])
        self._save()

    def _commitFolder(self):
        """Keep the typed folder when it is a full path; otherwise show the saved one again."""
        store = self._tracker.store
        if store.setDownloadFolder(self.folderCtrl.GetValue()):
            self._save()
            return
        ui.message(_("Use a full path"))
        self.folderCtrl.ChangeValue(store.downloadFolder)

    def _commitToken(self):
        """Keep the typed token when it looks like one; otherwise show the saved one again."""
        store = self._tracker.store
        if store.setToken(self.tokenCtrl.GetValue()):
            setAccessToken(store.token)
            self._save()
            return
        ui.message(_("Not valid"))
        self.tokenCtrl.ChangeValue(store.token)

    def _onTokenKillFocus(self, event):
        self._commitToken()
        event.Skip()

    def _onFolderKillFocus(self, event):
        self._commitFolder()
        event.Skip()

    def _onBrowse(self, event):
        start = self.folderCtrl.GetValue().strip()
        if not os.path.isdir(start):
            start = ""
        with wx.DirDialog(self, _("Download folder"), defaultPath=start) as folderDialog:
            if folderDialog.ShowModal() == wx.ID_OK:
                self.folderCtrl.ChangeValue(folderDialog.GetPath())
                self._commitFolder()

    def _onCharHook(self, event):
        code = event.GetKeyCode()
        focus = self.FindFocus()
        if code == wx.WXK_ESCAPE:
            if focus is self.findCtrl:
                self._hideFind()
                return
            self._finish()
            return
        if code == ord("G") and event.AltDown() and not event.ControlDown():
            self._showMoveMenu()
            return
        if event.ControlDown():
            handled = self._onControlKey(code, focus)
        elif code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            handled = self._onEnterKey(focus)
        else:
            handled = self._onPlainKey(code, focus)
        if not handled:
            event.Skip()

    def _onControlKey(self, code, focus):
        """Ctrl+Tab switches the page, Ctrl+D stars, Ctrl+F finds. Returns True when the key was used."""
        if code == wx.WXK_TAB:
            self._setView("release" if self._view == "favorite" else "favorite", True)
            return True
        if code == ord("A") and focus is self.ownerList:
            self._selectAllDevelopers()
            return True
        if code == ord("D") and focus in (self.repoList, self.releaseList, self.fileList):
            self._toggleFavorite()
            return True
        if code == ord("F") and focus in (self.ownerList, self.repoList, self.releaseList, self.fileList, self.findCtrl):
            self._showFind()
            return True
        return False

    def _onPlainKey(self, code, focus):
        if code == wx.WXK_DOWN and focus is self.findCtrl:
            self._focusResults()
            return True
        if code == wx.WXK_DELETE and focus is self.groupChoice:
            self._deleteShownGroup()
            return True
        if code == wx.WXK_DELETE and focus is self.ownerList:
            self._onRemove(None)
            return True
        if code == wx.WXK_DELETE and focus is self.repoList and self._view == "favorite":
            self._toggleFavorite()
            return True
        return False

    def _onEnterKey(self, focus):
        if focus is self.findCtrl:
            self._focusResults()
            return True
        if focus is self.ownerList and self._repoRows:
            self.repoList.SetFocus()
            return True
        if focus is self.fileList:
            asset = self._selectedFile()
            if asset is not None:
                self._downloadFile(asset)
            return True
        if focus in (self.ownerList, self.repoList, self.releaseList):
            self._onDetails(None)
            return True
        return False

    def _finish(self):
        global _dialog
        if self._finished:
            return
        self._finished = True
        _dialog = None
        self._closing = True
        self._findGeneration += 1
        self._stopWatchdog()
        self._stopFindTimer()
        self._stopSelectionTimer()
        owner = self._selectedOwner()
        if owner is not None and self._view == "release":
            self._tracker.store.setLastOwner(owner.name)
        self._commitFolder()
        self._commitToken()
        self._save()
        gui.mainFrame.postPopup()
        self.Destroy()


def _reportRowText(item, group):
    text = "%s %s" % (item["repo"], item["tag"])
    if item["prerelease"]:
        text += " " + _("(pre-release)")
    text += ", " + time.strftime("%H:%M", time.localtime(item["time"]))
    return text + ", " + group if group else text


class ReportDialog(wx.Dialog):
    def __init__(self, parent, tracker):
        super().__init__(parent, title=_("Report today"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._tracker = tracker
        self._finished = False
        self._items = []
        panel = wx.Panel(self)
        mainSizer = wx.BoxSizer(wx.VERTICAL)
        label = wx.StaticText(panel, label=_("Releases today:"))
        mainSizer.Add(label, 0, wx.ALL, 10)
        self.listBox = wx.ListBox(panel, style=wx.LB_SINGLE, size=(560, 260))
        mainSizer.Add(self.listBox, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)
        self.listBox.Bind(wx.EVT_RIGHT_DOWN, self._onRightDown)
        self.listBox.Bind(wx.EVT_CONTEXT_MENU, self._onContextMenu)

        buttonRow = wx.BoxSizer(wx.HORIZONTAL)
        for buttonLabel, handler in (
            (_("&Details"), self._onDetails),
            (_("&Open page"), self._onOpen),
            (_("Close"), lambda evt: self._finish()),
        ):
            button = wx.Button(panel, label=buttonLabel)
            button.Bind(wx.EVT_BUTTON, handler)
            buttonRow.Add(button, 0, wx.RIGHT, 6)
        mainSizer.Add(buttonRow, 0, wx.ALL, 10)
        panel.SetSizer(mainSizer)
        frameSizer = wx.BoxSizer(wx.VERTICAL)
        frameSizer.Add(panel, 1, wx.EXPAND)
        self.SetSizerAndFit(frameSizer)
        self.Bind(wx.EVT_CLOSE, lambda evt: self._finish())
        self.Bind(wx.EVT_CHAR_HOOK, self._onCharHook)
        self.CentreOnScreen()
        self.refresh()
        self.listBox.SetFocus()
        log.info("GithubTracker: report today opened, %d releases" % len(self._items))

    def refresh(self):
        """Rebuild the list from the stored notifications and keep the selected release."""
        current = self._selectedItem()
        keep = (repoKey(current["repo"]), current["id"]) if current else None
        self._items = self._tracker.store.reportToday(time.time())
        self._tracker.store.markShown({(repoKey(item["repo"]), item["id"]) for item in self._items})
        store = self._tracker.store
        self.listBox.Set([_reportRowText(item, store.groupOf(ownerOf(item["repo"]))) for item in self._items])
        if not self._items:
            return
        index = 0
        for position, item in enumerate(self._items):
            if keep == (repoKey(item["repo"]), item["id"]):
                index = position
                break
        self.listBox.SetSelection(index)

    def _selectedItem(self):
        index = self.listBox.GetSelection()
        if index == wx.NOT_FOUND or index >= len(self._items):
            return None
        return self._items[index]

    def _onDetails(self, event):
        item = self._selectedItem()
        if item is None:
            return
        dialogs.showReport(item["repo"], releaseDetailsText(item))
        self._tracker.store.markSeen(item["repo"])
        refreshDialog()

    def _onOpen(self, event):
        item = self._selectedItem()
        if item is None:
            return
        url = item["url"] if item["url"] else "https://github.com/%s/releases" % item["repo"]
        if openGithubUrl(url):
            self._tracker.store.markSeen(item["repo"])
            refreshDialog()

    def _download(self, item, asset, named):
        label = asset["name"] if named else "%s %s" % (shortName(item["repo"]), item["tag"])
        release_download.beginDownload(label, asset, self._tracker.store.downloadFolder)

    def _toggleMute(self, repo):
        store = self._tracker.store
        muted = not store.isMuted(repo)
        store.setMuted(repo, muted)
        try:
            store.save()
        except OSError:
            log.warning("GithubTracker: could not save the mute choice", exc_info=True)
        self.refresh()
        refreshDialog()
        ui.message((_("Muted {name}") if muted else _("Unmuted {name}")).format(name=shortName(repo)))

    def _onRightDown(self, event):
        """A right click selects the row under the pointer so the menu is about that row."""
        index = self.listBox.HitTest(event.GetPosition())
        if index != wx.NOT_FOUND:
            self.listBox.SetSelection(index)
        event.Skip()

    def _onContextMenu(self, event):
        item = self._selectedItem()
        if item is None:
            return
        menu = wx.Menu()
        fillReleaseMenu(
            menu, item["repo"], item["tag"], item["assets"],
            lambda asset, named: self._download(item, asset, named), copyUrlText, openGithubUrl,
        )
        store = self._tracker.store
        entry = menu.Append(wx.ID_ANY, _("Unmute &notifications") if store.isMuted(item["repo"]) else _("Mute &notifications"))
        menu.Bind(wx.EVT_MENU, lambda evt: self._toggleMute(item["repo"]), entry)
        position = event.GetPosition()
        if position == wx.DefaultPosition:
            position = wx.Point(20, 20)
        else:
            position = self.listBox.ScreenToClient(position)
        self.listBox.PopupMenu(menu, position)
        menu.Destroy()

    def _onCharHook(self, event):
        code = event.GetKeyCode()
        if code == wx.WXK_ESCAPE:
            self._finish()
            return
        if code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and self.FindFocus() is self.listBox:
            self._onDetails(None)
            return
        event.Skip()

    def _finish(self):
        global _reportDialog
        if self._finished:
            return
        self._finished = True
        _reportDialog = None
        gui.mainFrame.postPopup()
        self.Destroy()


def showReport():
    global _reportDialog
    if _tracker is None:
        ui.message(_("Tracker not running"))
        return
    if _reportDialog is not None:
        try:
            _reportDialog.refresh()
            _reportDialog.Raise()
            _reportDialog.listBox.SetFocus()
            return
        except RuntimeError:
            _reportDialog = None
    if not _tracker.store.reportToday(time.time()):
        ui.message(_("No releases today"))
        return
    gui.mainFrame.prePopup()
    _reportDialog = ReportDialog(gui.mainFrame, _tracker)
    _reportDialog.Show()
    _reportDialog.Raise()
    floatingMenu.raiseDialogToFront(_reportDialog)


def refreshReport():
    global _reportDialog
    if _reportDialog is None:
        return
    try:
        _reportDialog.refresh()
    except RuntimeError:
        _reportDialog = None


def closeReport():
    global _reportDialog
    if _reportDialog is None:
        return
    dialog = _reportDialog
    try:
        dialog._finish()
    except RuntimeError:
        _reportDialog = None
        log.debugWarning("GithubTracker: the report dialog was already destroyed", exc_info=True)


def showFavorites():
    showDialog(gui.mainFrame, "favorite")


def showReleases():
    showDialog(gui.mainFrame, "release")


def showDialog(parent, view=None):
    """Open the tracker on the given page, or on the page that was shown last."""
    global _dialog
    if _tracker is None:
        ui.message(_("Tracker not running"))
        return
    if _dialog is not None:
        try:
            if view is not None:
                _dialog._setView(view, True)
            _dialog.Raise()
            _dialog.focusFirstList()
            return
        except RuntimeError:
            _dialog = None
    if view in VIEWS:
        _tracker.store.setView(view)
    gui.mainFrame.prePopup()
    _dialog = TrackerDialog(parent, _tracker)
    _dialog.Show()
    _dialog.Raise()
    floatingMenu.raiseDialogToFront(_dialog)


def refreshDialog():
    global _dialog
    if _dialog is None:
        return
    try:
        _dialog.refresh()
    except RuntimeError:
        _dialog = None


def closeDialog():
    global _dialog
    if _dialog is None:
        return
    dialog = _dialog
    try:
        dialog._finish()
    except RuntimeError:
        _dialog = None
        log.debugWarning("GithubTracker: the dialog was already destroyed", exc_info=True)
