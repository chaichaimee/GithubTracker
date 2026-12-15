![NVDA Logo](https://www.nvaccess.org/files/nvda/documentation/userGuide/images/nvda.ico)

# GithubTracker

Never miss a new release from the developers you follow on GitHub.

**author:** chai chaimee

**url:** https://github.com/chaichaimee/GithubTracker

## Introduction

GithubTracker keeps an eye on GitHub for you. Add the developers or the individual repositories you care about, and the add-on checks them in the background and tells you as soon as a new release appears. You can then read the release notes, open the release page, or download the release file straight to your computer, all from simple, keyboard-friendly lists and menus.

It is built for people who follow add-on authors and other developers: instead of visiting each repository to see whether something new was published, the tracker brings the news to you, marks what is new, and keeps a daily report of every release it announced.

## Hot Keys

**Alt+Windows+G**

- Single Tap : Open the Release tracker window (if the menu is open, close it)
- Double Tap : Open the GithubTracker menu

The gesture can be changed in NVDA's Input Gestures dialog, under the GithubTracker category.

## Features

### The GithubTracker Menu

A small floating menu opens on Double Tap. Use **Up Arrow** and **Down Arrow** to move (the selection wraps from the last item to the first, and back), **Enter** to run the selected item, and **Escape** to close it. The menu also closes by itself after 20 seconds without a key press, and when you switch to another window. After a choice, you return to the window you were working in.

The menu contains three items:

1. **Release tracker...** opens the main Release tracker window.
2. **Report today...** opens the list of releases that were announced today.
3. **Check new releases now** checks everything you track immediately and says "Checking releases..." while it starts.

### The Release Tracker Window

This is the main window. It has two lists: **Developers** and **Repositories**. The Repositories list always shows the repositories of the developer selected in the Developers list.

Each row is read in plain words:

- A developer row shows the display name, for example "Chai Chaimee, new".
- A repository row shows the repository name and the tag of its latest release, for example "GithubTracker 1.2.0".
- "(pre-release)" is added when the latest release is a pre-release. The latest release is the newest one that is not a pre-release; if there is none, the newest release.
- "new" is added when there is a release (or, for a followed developer, a repository) you have not looked at yet.
- "waiting" means the repository has not been checked yet. "no releases" means it has none.
- "error: ..." or "check failed: ..." gives the reason when GitHub could not be asked: not found, network error, rate limit, bad data, or an HTTP code.

Developers whose name is marked "new" come first. Other developers follow in alphabetical order of their display names. In the Repositories list, repositories with a new release come first and the rest keep their order.

Keyboard use:

- **Enter** on a developer moves to that developer's repositories (or opens Details when there are none).
- **Enter** on a repository opens its Details.
- **Escape** closes the window.
- The context menu key or a right click opens a menu for the selected row (see "Context Menus").

The buttons are: **Add...** (Alt+A), **Edit...** (Alt+E), **Remove** (Alt+R), **Check now** (Alt+C), **Details** (Alt+D), **Open page** (Alt+O), **Mark all seen** (Alt+S) and **Close**.

### Adding a Developer or a Repository

You can follow a whole developer, which tracks all of that developer's own repositories (forks and archived repositories are left out), or follow a single repository.

Step by step:

1. In the Release tracker window, press **Alt+A** (Add...).
2. In "Developer or repository", type or paste what you want to follow. These forms are accepted: **chaichaimee**, **chaichaimee/GithubTracker**, **https://github.com/chaichaimee** and **https://github.com/chaichaimee/GithubTracker**.
3. The "Display name" box fills itself with the name already used for that developer, or the developer's account name. Type your own name there if you prefer; once you do, it is no longer filled automatically.
4. Press **Enter** or the Add button. If the text is not a valid developer or repository, you hear "Not valid" and stay in the box.
5. You hear "Added" followed by the name, and a check starts at once.

If you add something that is already tracked, you hear "Already tracked". If only the display name changed, you hear "Display name updated". A repository you add by name is looked at once, and if it turns out to be a fork it is dropped and reported as "Fork skipped".

The first check of a new developer or repository only learns what already exists. Releases and repositories found at that first check are not announced as new.

### Display Names

Every developer is shown with a display name of up to 60 characters. To change it, select the developer and press **Alt+E** (Edit...), type the new name and press **Enter**. Leaving the box empty, or typing the account name itself, goes back to the account name.

### Reading Release Notes

Step by step:

1. Select a repository in the Repositories list.
2. Press **Enter** or **Alt+D** (Details).
3. A read-only window opens with the latest releases of that repository, up to five. Each shows the tag, "(pre-release)" when it applies, the publication date, and the release notes (the first 700 characters).
4. Press the **Copy** button to place the whole text on the clipboard, or **Escape** to close.
5. The repository is now marked as seen and its "new" mark disappears.

Details on a developer shows the list of that developer's repositories instead. If a repository has no releases you hear "No releases yet".

### Opening Pages and Marking Releases as Seen

**Open page** (Alt+O) opens GitHub in your browser: for a developer, the developer's profile; for a repository, the page of its latest release (or its releases page when there is none yet). Opening a repository's page marks it as seen.

**Mark all seen** (Alt+S) clears every "new" mark at once and says "All seen".

### Automatic Checks and Notifications

While NVDA runs, the add-on checks your list in the background. The first background check happens 45 seconds after NVDA starts. Two settings at the bottom of the window control this:

- **Interval** (Alt+I): how often to check. The choices are Off, 15 minutes, 30 minutes, 1 hour, 2 hours, 4 hours, 12 hours, 24 hours and 7 days. The default is 1 hour. With Off, no background checks happen, but you can still check by hand.
- **Notify** (Alt+N): how a new release is announced. **Speech** (the default) plays a short beep and then speaks, for example "New release: chaichaimee/GithubTracker 1.2.0". **Beep** plays two short beeps only. **Off** stays silent; the "new" marks still appear in the lists.

A new repository from a developer you follow is announced as "New repository", followed by its name.

To save requests, repositories that have been quiet for a long time are asked less often in the background: a repository whose latest release is older than 30 days is asked every 6 hours, and one older than 180 days, or with no releases, every 24 hours. Repositories with a recent release are asked at every check. **Check now** always asks every repository.

### Check Now

Press **Alt+C** in the window, or choose "Check new releases now" from the menu, to check everything immediately. A soft progress beep repeats while the check runs. When it ends you hear one summary, for example:

- "New release: ..." followed by each new release, "New repository: ..." and "Fork skipped: ...".
- "No new releases" when nothing is new.
- "Rate limit. Try after" and a time, when GitHub asked the add-on to wait. Background checks pause until then.
- "Check failed" with the reason, or "Failed" with a count, when some checks could not be done.

If nothing is tracked you hear "Nothing tracked", and if a check is already running you hear "Already checking".

### Report Today

Choose "Report today..." from the menu to see every release that was announced today, newest first. Each row reads like "chaichaimee/GithubTracker 1.2.0, 14:35". The add-on remembers the last 50 announced releases. If nothing was announced today you hear "No release notifications today".

In the report, **Enter** or **Details** shows the release notes and **Open page** opens the release on GitHub. The context menu offers the same download and link items as the tracker window. The list refreshes by itself after each check.

### Context Menus

Press the context menu key (or right click) on a row:

**On a developer:** Edit..., Open page, Copy URL.

**On a repository, and on a release in Report today:**

- **Download**: saves the release file. When the release has one file, the item shows its size, for example "Download 1.56 MB". When it has several files, Download opens a list of the files, each with its size.
- **Copy download URL**: copies the address of the file (also a list when there are several files).
- **Download source (zip)**: saves the source code of that release as a zip file.
- **Open repository**, **Open releases page** and **Copy repository link**.

Add-on packages (.nvda-addon) are listed first, then zip files, up to 12 files for each release.

### Downloading a Release

Step by step:

1. Select a repository (or a release in Report today) and open its context menu.
2. Choose **Download**, and when there are several files, choose the file you want.
3. You hear "Downloading" followed by the name. The download runs in the background, so you can keep working.
4. When it finishes, you hear a short beep and the file is in your download folder.

The file is first written under a temporary name and renamed only when it is complete. Files larger than 256 MB are refused. When GitHub provides a checksum for the file, the add-on verifies it and refuses a file that does not match. Only one download runs at a time ("A download is already in progress"). Messages you may hear: "Download failed", "Download failed: the file is too large", "Download failed: the file was empty" and "Download failed: the file does not match its checksum".

### Download Folder

The **Download folder** box (Alt+F) sets where files are saved. It must be a full path, otherwise you hear "Use a full path". Press **Browse...** (Alt+B) to pick a folder instead of typing. Leave the box empty to use the Windows Downloads folder. If Windows cannot tell where that is, you hear "Set a download folder".

### GitHub Token

The optional **Token** box (Alt+T) holds a GitHub access token. Its text is hidden. When a token is set, it is sent with the requests to the GitHub API, and only to the GitHub API. An empty box removes the token. If the text does not look like a token you hear "Not valid" and the saved value is shown again.

### Removing

Select a row and press **Alt+R** (Remove).

- On a developer: the developer and every repository listed under that name stop being tracked.
- On a repository you added by name: that repository stops being tracked.
- On a repository that comes from a followed developer: you hear "Part of a followed developer. Remove the developer." Remove the developer to stop tracking it.

You hear "Removed" followed by the name.

### Network Usage

GithubTracker connects to the internet to do its job. It contacts only GitHub:

- **api.github.com** to read the list of a developer's repositories and the releases of each repository.
- **github.com** to download a release file or a source zip, only when you choose Download.
- Your browser opens GitHub pages only when you choose Open page or Open repository.

If you enter a token, it is sent only to the GitHub API. Nothing is sent to anyone else.

### Where Your Data Is Kept

Your list, settings and notification history are stored on your computer, in NVDA's configuration folder under ChaiChaimee\GithubTracker. Each developer has its own file in the Developers folder there. Your settings are saved when you change them and when NVDA closes.

## Support Me

If this tool has made your life easier, consider fueling the next update with a small donation.

[![Support me](https://img.shields.io/badge/Donate-Support%20Me-blue?style=for-the-badge&logo=stripe)](https://buy.stripe.com/dRm9AU1xQ3Ds22N6VK1VK01)

Your support means the world. Let's build something great together

© 2026 Chai Chaimee NVDA Add-on Released under GNU GPL
