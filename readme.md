![NVDA Logo](https://www.nvaccess.org/files/nvda/documentation/userGuide/images/nvda.ico)

# GithubTracker

Follow the releases of other developers on GitHub, get notified the moment something new appears, and download it without leaving NVDA.

**author:** chai chaimee

**url:** https://github.com/chaichaimee/GithubTracker

## Introduction

GithubTracker watches the developers and repositories you choose on GitHub and tells you when a new release is published. Instead of visiting GitHub again and again, you keep one list inside NVDA and let the add-on do the checking in the background.

When a new release appears you can read its release notes, open its page, and download the add-on package or archive straight into your Downloads folder, all with the keyboard and with clear spoken feedback.

## Hot Keys

**Alt+Windows+G**

- Single Tap : Open the Release Tracker window
- Double Tap : Open the quick Menu

## Features

### Following Developers and Repositories

You can follow a whole developer or a single repository. When you follow a developer, GithubTracker lists all of that developer's own repositories and watches every one of them. Forks and archived repositories are left out. When the developer publishes a brand new repository, you are told about it.

The Add box accepts a full GitHub address, the form owner/name, or just the owner name. For example, github.com/chaichaimee follows a developer, while chaichaimee/GithubTracker follows one repository.

A repository you add by name that turns out to be a fork is skipped, and you hear that the fork was skipped.

To add a developer or a repository:

1. Press Alt+Windows+G once to open the Release Tracker window.
2. Press Alt+A to choose Add.
3. In the Developer or repository box, type the address or the name.
4. The Display name box fills itself with the owner name. Type another name there if you prefer a friendlier title.
5. Press Enter. If the text is not a valid address or name, you hear Not valid and stay in the box.
6. You hear Added followed by the name, and a check of the new entry starts at once.

If the entry is already in your list you hear Already tracked. If only the display name was different, you hear Display name updated.

### The Release Tracker Window

The window holds four lists that follow each other. Moving through one list updates the next one.

- Developers: every developer or owner you follow, shown by display name.
- Repositories: the repositories of the selected developer, each with its newest release tag. A pre-release is marked (pre-release) and the latest stable tag is added after it. A repository that has no release yet says no releases, and one that is not checked yet says waiting. A problem is shown as error with the reason.
- Releases: the recent releases of the selected repository, newest first, with the tag, the (pre-release) mark, and the publication date.
- Files: the downloadable files of the selected release, each with its size and, when the file name tells it, the system such as Windows 64-bit, 32-bit or ARM64. The last item is always the source code zip of that release.

Below the lists you find these buttons: Add, Edit, Remove, Check now, Details, Open page and Mark all seen. After them come the Interval, Notify, Download folder and Token settings, and the Close button.

Keys inside the window:

- Enter on the Developers list moves to the Repositories list.
- Enter on the Repositories list or the Releases list opens the Details window.
- Enter on the Files list downloads the selected file.
- Escape closes the window.

### New Release Markers

Developers and repositories that have something you have not looked at yet carry the word new at the end of their line. Those items always come first in the Developers and Repositories lists. If several items are new, they stay in their usual order, followed by the items that are not new.

The marker is cleared for a repository when you open its Details or its page. Mark all seen clears every marker at once and announces All seen.

### Automatic Checking

GithubTracker checks GitHub in the background. The Interval choice offers Off, 15 minutes, 30 minutes, 1 hour, 2 hours, 4 hours, 12 hours, 24 hours and 7 days. The default is 1 hour. With Off, nothing is checked until you use Check now.

The first background check runs shortly after NVDA starts. To save requests, a repository that has had no release for a long time is asked less often than an active one. A repository with a release in the last 30 days is asked on every check, one that is quieter is asked about every 6 hours, and one that has been silent for about half a year is asked about once a day. Check now always asks every repository.

If GitHub says you have made too many requests, checking pauses and you hear Rate limit followed by the time after which you can try again.

### Notifications

The Notify choice decides how you are told about new releases found by a background check:

- Speech: a short beep, then a spoken message such as New release: chaichaimee/GithubTracker 2027.1.0. New repositories and skipped forks are announced the same way.
- Beep: two short rising beeps and nothing is spoken.
- Off: no sound. The new markers still appear in the lists.

### Check Now

Use the Check now button, or Check new releases now in the quick menu, to look for news immediately.

1. Start the check. While it works you hear a soft beep every couple of seconds.
2. When it ends, the result is spoken. It lists new releases, new repositories and skipped forks.
3. If nothing is new, you hear No new releases. A problem is spoken as well, for example Check failed with the reason, or the rate limit time.

If nothing is followed you hear Nothing tracked. If a check is already running you hear Already checking.

### Release Details

Details opens a read-only window with the text of the selection. It has a Copy button that copies everything to the clipboard and a Close button. Escape closes it.

- On a developer: the list of that developer's repositories with their status.
- On a repository: its recent releases with tag, date and release notes.
- On a release or a file: the notes of that release. If the author wrote none, you read No release notes.

Very long release notes are shortened. Opening Details clears the new marker of that repository.

### Downloading Releases

GithubTracker offers the add-on packages (.nvda-addon) and zip archives that the developer uploaded to a release, and also the source code zip of the release tag.

To download a release:

1. Select the repository in the Repositories list to take its latest release, or select a release in the Releases list.
2. Open the context menu with the Applications key or a right click.
3. Choose Download. When the release has one file, the menu shows its size. When it has several files, Download opens a submenu that lists every file with its size and system, and you pick the one you need.
4. You hear Downloading followed by the name. The download runs in the background, so you can keep working.
5. A beep tells you that the file is saved. If something goes wrong you hear a message such as Download failed.

On the Files list you can also press Enter to download the selected file, or open its context menu for Download and Copy download URL.

Files are saved in the Download folder you set in the window. When the box is empty, the Downloads folder of Windows is used. Use Browse to choose a folder, or type a full path. A path that is not complete is refused with Use a full path.

Only one download runs at a time, and you hear A download is already in progress if you start another. Downloads come only from github.com. When GitHub provides a checksum, the saved file is verified against it, and files that are empty, too large or do not match are rejected.

### Context Menus

Every list has a context menu, opened with the Applications key or a right click. The items depend on what is selected.

- Developer: Edit, Open page, and Copy URL.
- Repository: Download, Copy download URL, Download source (zip), Open repository, Open releases page, and Copy repository link.
- Release: Open release page, followed by the same items as a repository for that release.
- File: Download and Copy download URL.

Open page, Open repository and Open releases page show the page in your web browser. Copy items put the address on the clipboard and you hear URL copied.

### Editing and Removing Entries

Edit changes the display name of the selected developer. Leave the name empty to go back to the owner name.

Remove deletes the selected entry and announces Removed with the name. Removing a developer also removes every repository listed under that name. A repository that came from a followed developer cannot be removed by itself. You hear Part of a followed developer. Remove the developer.

### Report Today

Report today lists the release notifications you received today, newest first. Each line shows the repository, the tag and the time. GithubTracker remembers the last 50 notifications.

1. Press Alt+Windows+G twice to open the quick menu.
2. Choose Report today.
3. Move through the list. Press Enter or choose Details to read the release notes, or choose Open page to see the release on GitHub.
4. Open the context menu on a line to download the files of that release.

If there were no notifications today you hear No release notifications today. The report updates by itself when a new check finishes.

### The Quick Menu

A double tap of Alt+Windows+G opens a small menu in the middle of the screen. It has three items: Release tracker, Report today and Check new releases now.

- Up and Down Arrow move through the items and wrap around at both ends.
- Enter runs the selected item. Choosing Check new releases now announces Checking releases.
- Escape closes the menu.
- The menu closes by itself if you leave it idle for about 20 seconds or switch to another window.
- A single tap of Alt+Windows+G while the menu is open also closes it.

When the menu closes, focus returns to the window you were using.

### GitHub Token

The Token box accepts an optional GitHub access token. It is hidden while you type and is used whenever GithubTracker contacts GitHub. A text that does not look like a token is refused with Not valid, and the saved token is shown again. Leave the box empty to work without a token.

### Settings Are Saved for You

Your followed developers and repositories, display names, interval, notification mode, download folder and token are saved automatically. They are kept when you restart NVDA, so you never need to set things up twice.

## Support Me

If this tool has made your life easier, consider fueling the next update with a small donation.

[![Support me](https://img.shields.io/badge/Donate-Support%20Me-blue?style=for-the-badge&logo=stripe)](https://buy.stripe.com/dRm9AU1xQ3Ds22N6VK1VK01)

Your support means the world. Let's build something great together

© 2026 Chai Chaimee NVDA Add-on Released under GNU GPL
