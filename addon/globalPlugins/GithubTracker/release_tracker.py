# release_tracker.py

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
    """File name of a developer in the Developers folder; the add-on name in front also avoids names Windows reserves."""
    return "%s_%s.json" % (ADDON_NAME, owner.lower())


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


def _cleanUnseen(unseen):
    cleaned = []
    for item in unseen:
        if not isinstance(item, dict) or not isinstance(item.get("repo"), str):
            continue
        cleaned.append({
            "repo": item["repo"], "id": _toInt(item.get("id")) or 0, "tag": str(item.get("tag", "")),
            "prerelease": bool(item.get("prerelease", False)), "url": str(item.get("url", "")),
            "kind": "repo" if item.get("kind") == "repo" else "release",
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
            self._unseen = _cleanUnseen(unseen)
            self._interval = interval if interval in INTERVAL_MINUTES else DEFAULT_INTERVAL
            self._alert = alert if alert in ALERT_MODES else "speech"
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
        try:
            names = sorted(
                name for name in os.listdir(self._folder)
                if name.startswith(ADDON_NAME + "_") and name.lower().endswith(".json")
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

    def removeTarget(self, target):
        with self._lock:
            self._targets = [item for item in self._targets if repoKey(item) != repoKey(target)]
            self._prune()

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
            return added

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
            return added

    def _addUnseen(self, repo, releaseId, tag, prerelease, url, kind):
        self._unseen.append({
            "repo": repo, "id": releaseId, "tag": tag, "prerelease": prerelease, "url": url, "kind": kind,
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
        return items

    def markSeen(self, repo=None):
        with self._lock:
            if repo is None:
                self._unseen = []
                return
            self._unseen = [item for item in self._unseen if repoKey(item["repo"]) != repoKey(repo)]

    def unseenCount(self, repo):
        with self._lock:
            return sum(1 for item in self._unseen if repoKey(item["repo"]) == repoKey(repo))

    def unseenReleaseIds(self, repo):
        with self._lock:
            return {
                item["id"] for item in self._unseen
                if item["kind"] == "release" and repoKey(item["repo"]) == repoKey(repo)
            }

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

    def owners(self):
        """One row per developer, showing the display name. Developers with something new come first."""
        with self._lock:
            rows = []
            newRows = []
            groups = sorted(self._groups(), key=lambda item: (self.titleOf(item["owner"]).casefold(), item["owner"].casefold()))
            for group in groups:
                text = self.titleOf(group["owner"])
                entry = self._developers.get(repoKey(group["developer"])) if group["developer"] else None
                if entry is not None and entry["error"]:
                    text += ", " + _("error: {reason}").format(
                        reason=errorText(entry["error"]["kind"], entry["error"]["detail"]),
                    )
                isNew = any(self.unseenCount(name) for name in group["names"])
                if isNew:
                    text += ", " + _("new")
                (newRows if isNew else rows).append(Row("developer", group["owner"], group["developer"], text))
            return newRows + rows

    def repoRows(self, owner):
        """One row per repository of a developer. Repositories with a new release come first, the rest keep their order."""
        with self._lock:
            explicit = {repoKey(item): item for item in self._targets if not isDeveloper(item)}
            for group in self._groups():
                if repoKey(group["owner"]) == repoKey(owner):
                    rows = [self._repoRow(name, explicit.get(repoKey(name))) for name in group["names"]]
                    rows.sort(key=lambda row: self.unseenCount(row.name) == 0)
                    return rows
            return []

    def removeOwner(self, owner):
        """Stop tracking a developer and every repository listed under that name."""
        with self._lock:
            self._targets = [item for item in self._targets if repoKey(ownerOf(item)) != repoKey(owner)]
            self._prune()

    def _repoRow(self, name, target):
        label = shortName(name)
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
        self._beeper = None
        self._manualDone = None

    def start(self):
        release_download.prepare()
        self._startedAt = time.time()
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

    def _cycle(self, manual):
        """Runs with the cycle lock held and releases it."""
        result = CycleResult(manual)
        try:
            try:
                self._runCycle(result)
            except Exception:
                log.error("GithubTracker: check failed", exc_info=True)
                result.failed += 1
        finally:
            self._lastRun = time.time()
            self._cycleLock.release()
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
        halt = threading.Event()
        lock = threading.Lock()
        self._runBounded(
            developers, lambda target: self._checkDeveloper(target, result, lock, halt), halt, result, lock,
        )
        if result.aborted:
            return
        order = {repoKey(target): index for index, target in enumerate(developers)}
        result.newRepos.sort(key=lambda name: order.get(repoKey(ownerOf(name)), 0))
        result.errors.sort(key=lambda item: order.get(repoKey(item[0]), 0))
        if result.rateLimitedUntil is None:
            self._checkRepos(result)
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
        with lock:
            result.newRepos.extend(added)
            if fetched.status == "rateLimited":
                self._blockForRate(result, fetched, time.time())
                halt.set()
            elif fetched.status == "error":
                result.failed += 1
                result.errors.append((target, fetched.errorKind, fetched.detail))

    def _checkRepos(self, result):
        names = self.store.trackedRepos()
        halt = threading.Event()
        lock = threading.Lock()
        self._runBounded(names, lambda name: self._checkRepo(name, result, lock, halt), halt, result, lock)
        order = {repoKey(name): index for index, name in enumerate(names)}
        result.newReleases.sort(key=lambda item: order.get(repoKey(item[0]), 0))
        result.skippedForks.sort(key=lambda name: order.get(repoKey(name), 0))
        result.errors.sort(key=lambda item: order.get(repoKey(item[0]), 0))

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
        if result.newReleases:
            parts.append(_("New release: {releases}").format(
                releases=", ".join(self._releaseText(item) for item in result.newReleases),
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
        if not newText:
            return
        mode = self.store.alert
        if mode == "speech":
            tones.beep(1000, 60)
            ui.message(newText)
        elif mode == "beep":
            tones.beep(880, 60)
            tones.beep(1100, 60)

    def applyTarget(self, text, title=""):
        """Add a developer or a repository and set the display name of its owner.

        Returns invalid, added, updated (only the display name changed) or same.
        """
        target = parseTarget(text)
        if target is None:
            return "invalid"
        changed = self.store.setTitle(ownerOf(target), title)
        added = self.store.addTarget(target)
        if added or changed:
            try:
                self.store.save()
            except OSError:
                log.warning("GithubTracker: could not save the stored data", exc_info=True)
        if added:
            return "added"
        return "updated" if changed else "same"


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
        label = wx.StaticText(self, label=_("Developer or repository:"))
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
    def __init__(self, parent, current, onText):
        super().__init__(parent, title=_("Edit"))
        self._onText = onText
        self._finished = False
        mainSizer = wx.BoxSizer(wx.VERTICAL)
        label = wx.StaticText(self, label=_("&Display name:"))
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
        super().__init__(parent, title=_("Release tracker"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._tracker = tracker
        self._finished = False
        self._ownerRows = []
        self._repoRows = []
        self._releaseRows = []
        self._fileRows = []
        panel = wx.Panel(self)
        mainSizer = wx.BoxSizer(wx.VERTICAL)
        ownerLabel = wx.StaticText(panel, label=_("Developers:"))
        mainSizer.Add(ownerLabel, 0, wx.LEFT | wx.TOP | wx.RIGHT, 10)
        self.ownerList = wx.ListBox(panel, style=wx.LB_SINGLE, size=(560, 110))
        mainSizer.Add(self.ownerList, 0, wx.ALL | wx.EXPAND, 10)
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
        for label, handler in (
            (_("&Add..."), self._onAdd),
            (_("&Edit..."), self._onEdit),
            (_("&Remove"), self._onRemove),
            (_("&Check now"), self._onCheck),
            (_("&Details"), self._onDetails),
            (_("&Open page"), self._onOpen),
            (_("Mark all &seen"), self._onMarkSeen),
        ):
            button = wx.Button(panel, label=label)
            button.Bind(wx.EVT_BUTTON, handler)
            buttonRow.Add(button, 0, wx.RIGHT, 6)
        mainSizer.Add(buttonRow, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        optionRow = wx.BoxSizer(wx.HORIZONTAL)
        intervalLabelCtrl = wx.StaticText(panel, label=_("&Interval:"))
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
        self.refresh()
        self.ownerList.SetFocus()
        first = self._ownerRows[0].text if self._ownerRows else "none"
        log.info("GithubTracker: dialog opened, %d developers, first: %s" % (len(self._ownerRows), first))

    def refresh(self, keepOwner=None):
        """Rebuild both lists from the stored data and keep the selected developer and repository."""
        owner = self._selectedOwner()
        keepName = keepOwner or (owner.name if owner else None)
        self._ownerRows = self._tracker.store.owners()
        self.ownerList.Set([row.text for row in self._ownerRows])
        if self._ownerRows:
            index = 0
            for position, row in enumerate(self._ownerRows):
                if keepName and repoKey(row.name) == repoKey(keepName):
                    index = position
                    break
            self.ownerList.SetSelection(index)
        self._fillRepos()

    def _fillRepos(self):
        previous = self._selectedRepo()
        keepName = previous.name if previous else None
        owner = self._selectedOwner()
        self._repoRows = self._tracker.store.repoRows(owner.name) if owner else []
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

    def _selectedOwner(self):
        index = self.ownerList.GetSelection()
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
        dialog = _AddDialog(self, self._addTarget, self._tracker.store.titleOf)
        gui.mainFrame.prePopup()
        dialog.Show()
        dialog.Raise()
        floatingMenu.raiseDialogToFront(dialog)

    def _addTarget(self, target, title):
        state = self._tracker.applyTarget(target, title)
        if state == "same":
            ui.message(_("Already tracked"))
            return
        self.refresh(keepOwner=ownerOf(target))
        if state == "updated":
            ui.message(_("Display name updated"))
            return
        ui.message(_("Added {name}").format(name=target))
        self._tracker.checkNow()

    def _onEdit(self, event):
        owner = self._selectedOwner()
        if owner is None:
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
        row = self._current()
        if row is None:
            return
        if row.kind == "developer":
            self._tracker.store.removeOwner(row.name)
            label = self._tracker.store.titleOf(row.name)
        else:
            if row.target is None:
                ui.message(_("Part of a followed developer. Remove the developer."))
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
        if row.kind == "developer":
            lines = [item.text for item in self._repoRows]
            body = "\n".join(lines) if lines else _("No repositories yet")
            dialogs.showReport(self._tracker.store.titleOf(row.name), body)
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
            listBox.SetSelection(index)
            if listBox is self.ownerList:
                self._fillRepos()
            elif listBox is self.repoList:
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
        if row.kind == "developer":
            page = "https://github.com/" + row.name
            item = menu.Append(wx.ID_ANY, _("&Edit..."))
            menu.Bind(wx.EVT_MENU, lambda evt: self._onEdit(None), item)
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

    def _fillRepoMenu(self, menu, row):
        latest = latestOf(self._tracker.store.recentOf(row.name))
        fillReleaseMenu(
            menu, row.name, latest["tag"] if latest else "", self._tracker.store.latestAssets(row.name),
            lambda asset, named: self._download(row, asset, named), self._copyText, self._openUrl,
        )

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
        if code == wx.WXK_ESCAPE:
            self._finish()
            return
        if code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            focus = self.FindFocus()
            if focus is self.ownerList and self._repoRows:
                self.repoList.SetFocus()
                return
            if focus is self.fileList:
                asset = self._selectedFile()
                if asset is not None:
                    self._downloadFile(asset)
                return
            if focus is self.ownerList or focus is self.repoList or focus is self.releaseList:
                self._onDetails(None)
                return
        event.Skip()

    def _finish(self):
        global _dialog
        if self._finished:
            return
        self._finished = True
        _dialog = None
        self._commitFolder()
        self._commitToken()
        gui.mainFrame.postPopup()
        self.Destroy()


def _reportRowText(item):
    text = "%s %s" % (item["repo"], item["tag"])
    if item["prerelease"]:
        text += " " + _("(pre-release)")
    return text + ", " + time.strftime("%H:%M", time.localtime(item["time"]))


class ReportDialog(wx.Dialog):
    def __init__(self, parent, tracker):
        super().__init__(parent, title=_("Report today"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._tracker = tracker
        self._finished = False
        self._items = []
        panel = wx.Panel(self)
        mainSizer = wx.BoxSizer(wx.VERTICAL)
        label = wx.StaticText(panel, label=_("Releases today, newest first:"))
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
        self.listBox.Set([_reportRowText(item) for item in self._items])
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
        ui.message(_("No release notifications today"))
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


def showDialog(parent):
    global _dialog
    if _tracker is None:
        ui.message(_("Tracker not running"))
        return
    if _dialog is not None:
        try:
            _dialog.Raise()
            _dialog.ownerList.SetFocus()
            return
        except RuntimeError:
            _dialog = None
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
