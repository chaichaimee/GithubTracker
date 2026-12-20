![NVDA Logo](https://www.nvaccess.org/files/nvda/documentation/userGuide/images/nvda.ico)

# GithubTracker

Follow the releases of other developers on GitHub, and get told the moment a new one appears.

**author:** chai chaimee

**url:** https://github.com/chaichaimee/GithubTracker

## Introduction

GithubTracker lets you follow the releases of other developers on GitHub without opening a browser. Add a developer, or just one repository, and the add-on keeps watching it in the background. When a new release or a new repository appears, NVDA tells you.

From one window you can see every developer you follow, their repositories, the recent releases of each one, and the files attached to a release. You can read the release notes, open the GitHub page, copy links, and download an add-on package or a zip file straight into your Downloads folder.

You can also mark favorite repositories, mute the ones you do not want alerts from, and ask for a report of everything that was released today.

## Hot Keys

**Alt+Windows+G**

- Single Tap : Open the Release tracker window
- Double Tap : Open the Menu

**Alt+Windows+G (while the Menu is open)**

- Single Tap : Close the Menu and return to the previous window

**Menu keys**

- **Up Arrow / Down Arrow** : Move through the Menu items (it wraps around at both ends)
- **Enter** : Run the selected Menu item
- **Escape** : Close the Menu and return to the previous window

**Tracker window keys**

- **Ctrl+Tab** : Switch between the Release tracker page and the Favorite tracker page
- **Ctrl+F** : Show the Find field and move to it
- **Ctrl+D** : Add or remove the selected repository from your favorites (in the Repositories, Releases or Files list)
- **Enter** : In the Developers list: move to the Repositories list. In the Repositories or Releases list: open Details. In the Files list: download the selected file. In the Find field: move to the results
- **Delete** : In the Developers list: remove the selected developer. In the Repositories list of the Favorite tracker page: remove the selected repository from your favorites
- **Down Arrow (in the Find field)** : Move to the results
- **Escape** : Close the Find field when you are in it; otherwise close the window

**Shortcuts of the window controls**

- **Alt+V** : View
- **Alt+A** : Add
- **Alt+E** : Edit
- **Alt+R** : Remove
- **Alt+C** : Check now
- **Alt+D** : Details
- **Alt+O** : Open page
- **Alt+S** : Mark all seen
- **Alt+K** : Check every
- **Alt+N** : Notify
- **Alt+F** : Download folder
- **Alt+B** : Browse
- **Alt+T** : Token

## Features

### The Menu

Press **Alt+Windows+G** twice quickly to open a small floating Menu. It takes the focus at once and has four items:

- **Release tracker...** opens the tracker window on the Release tracker page.
- **Favorite tracker...** opens the tracker window on the Favorite tracker page.
- **Report today...** shows the releases you were notified about today.
- **Check new releases now** checks everything you follow right away and speaks "Checking releases...".

Choose an item with the arrow keys and press Enter, or double-click it. Escape closes the Menu and brings you back to the window you were in. The Menu also closes by itself after 20 seconds without a key press, or when you switch to another window.

### The Tracker Window

A single tap on **Alt+Windows+G** opens the tracker window on the page you used last. The window title tells you which page you are on: Release tracker or Favorite tracker. If the window is already open, it is brought to the front instead of opening a second one.

The window contains these parts, from top to bottom:

- **View**: a choice between the Release tracker page and the Favorite tracker page.
- **Developers**: the list of developers you follow (Release tracker page only).
- **Find**: a search field that appears when you press Ctrl+F.
- **Repositories**: the repositories of the selected developer.
- **Releases**: the recent releases of the selected repository, newest first, each with its tag, its date and the word "pre-release" or "new" where it applies.
- **Files**: the files of the selected release.
- **Buttons**: Add, Edit, Remove, Check now, Details, Open page and Mark all seen.
- **Settings**: Check every, Notify, Download folder with a Browse button, and Token.
- **Close**.

When you move through a list, the lists below it follow your selection. Select a developer and the Repositories list changes. Select a repository and the Releases list changes. Select a release and the Files list changes.

### The Developers List

The first row is always **All, repositories** followed by the number of repositories you follow. The second row is **New releases** followed by a count of the repositories that currently carry the new label. Selecting one of these two rows lists the matching repositories from every developer in the Repositories list. After them comes one row per developer, shown with the display name you gave it.

Developers with new activity are placed first, the most recently updated one on top. After them, the other developers follow in alphabetical order. A row can also end with the words "new", "muted" or an error reason such as "not found", "network error" or "rate limit".

### Adding a Developer or a Repository

You can follow a whole developer, which tracks every repository of that developer, or only one repository. Forks and archived repositories of a developer are left out. A repository you add by name that turns out to be a fork is skipped and announced as "Fork skipped".

The address can be typed in any of these forms: a full GitHub link, **owner**, or **owner/repository**.

1. Open the tracker window on the Release tracker page.
2. Press **Alt+A** (Add...). The Add window opens with the focus in the URL field.
3. Type or paste the address, for example https://github.com/chaichaimee or chaichaimee/GithubTracker.
4. The Display name field fills itself with the name already used for that developer, or stays empty. Type your own name there if you prefer; once you type, it is no longer replaced.
5. Press Enter, or choose Add. If the address is not valid, NVDA says "Not valid" and the focus returns to the URL field.
6. NVDA says "Added" followed by the name, and tells you whether all repositories or only that repository are followed. If it was already followed, you hear "already added" and nothing changes.
7. A check of the new entry starts automatically.

To change a display name later, select the developer and press **Alt+E** (Edit...). Leave the name empty to go back to the developer's own name.

### Removing a Developer or a Repository

On the Release tracker page, select a developer and press **Delete** or **Alt+R** to stop following that developer and every repository listed under that name. A repository that you added by name can be removed from the Repositories list in the same way. A repository that comes from a followed developer cannot be removed alone; NVDA says "Remove the developer instead". The first two rows cannot be removed.

### Repository Rows

Each repository is spoken with its latest release, followed by short labels:

- The name and the newest tag, for example "GithubTracker 2027.1.0".
- "(pre-release)" when the newest release is a pre-release, followed by "stable" and the newest stable tag when there is one.
- "no releases" when the repository has no release, and "waiting" when it has not been checked yet.
- "new", "favorite" and "muted" when they apply.
- "error" or "check failed" with a reason when GitHub could not be reached or answered with a problem.

Repositories with new activity come first. On the All and New releases rows the names are shown as owner/repository by default; see Display Format below.

### New Releases and the New Label

When a check finds a release that was not there before, the repository and its developer receive the "new" label and move to the top of their lists. The label stays for 24 hours after a tracker window first lists it. It is cleared earlier when you open Details, choose Open page for that repository, or press Mark all seen.

The first time a developer or repository is checked, its existing releases are only recorded, so you are not flooded with alerts for old releases.

When a followed developer publishes a new repository, you are told "New repository" with its name.

### Details and Release Notes

1. Select a repository or a release.
2. Press **Enter** or **Alt+D** (Details).
3. A read-only window opens with the release notes. With a release selected, you see that release. With only a repository selected, you see its recent releases one after another, each with its tag, its date and its notes. With a developer selected, you see the list of its repositories. With All or New releases selected, you see the list of the repositories in them.
4. Press **Alt+C** to copy the whole text, or Escape to close the window.

### Opening GitHub Pages

Press **Alt+O** (Open page) to open the page in your browser. For a developer this is the developer's GitHub page. For a repository it is the release page of the selected release, or the page of its latest release, or its releases page when none is known. If the web address cannot be opened, NVDA says "Could not open the browser".

### Downloading a Release

The add-on can download the add-on packages (.nvda-addon) and zip files attached to a release, and also the source code zip of a release tag. Files are saved in the Download folder you chose, or in the Windows Downloads folder when you chose none.

1. Select the repository and the release you want.
2. Move to the Files list. Each file is spoken with its size and, when the file name says so, its system such as Windows 64-bit. The last entry is the source code zip.
3. Press **Enter** on the file you want. You can also open the context menu with the Applications key or Shift+F10 and choose Download.
4. NVDA says "Downloading" and the file name. The download runs in the background, so you can keep working.
5. When the file is saved, you hear a beep. If something goes wrong, NVDA says "Download failed" with the reason, for example not enough disk space, a file that is empty or too large, or a file that does not match its checksum.

Only one download can run at a time. If you start another, NVDA says "A download is already in progress". The partly downloaded file is removed if the download fails.

To choose a different folder, type a full path in the Download folder field or press **Alt+B** (Browse...) and pick one. A path that is not complete is refused with "Use a full path". Leave the field empty to use the Windows Downloads folder.

### Context Menus

Press the Applications key or Shift+F10 on a row, or right-click it, to open a menu for that row.

- **On a developer:** Add, Edit, Delete, Mute notifications or Unmute notifications, Open page, Copy URL.
- **On a repository:** Add to favorites or Remove from favorites, Mute or Unmute notifications, Download, Copy download URL, Download source (zip), Open repository, Open releases page, Copy repository link.
- **On a release:** Open release page, and the same download and link items for that release.
- **On a file:** Download and Copy download URL.
- **On the All or New releases row:** Add, and Display format.

When a release has more than one file, Download and Copy download URL open a submenu that lists the files.

### Favorites

Favorites let you put the repositories you care about on a page of their own.

1. On the Release tracker page, select a repository.
2. Press **Ctrl+D**, or choose Add to favorites in the context menu. NVDA says "Added" with the name. Repeat the step to remove it.
3. Press **Ctrl+Tab** to switch to the Favorite tracker page. It lists only your favorite repositories, and the row "All, favorites" shows how many there are.

The Favorite tracker page has no Developers list, no Add and no Edit. There the Remove button is called Remove favorite and only takes the star away; the developer and the repository stay tracked. Delete in the Repositories list does the same. When a favorite repository gets a new release, the notification starts with "Favorite release" and uses a higher beep.

### Muting Notifications

Mute a developer or a repository when you want to keep following it without being alerted. Open the context menu and choose **Mute notifications**; choose **Unmute notifications** to undo it. A muted developer mutes all of its repositories, unless a repository is given its own choice. Muted items are still checked and listed, are marked "muted", and do not appear in Report today.

### Find

1. Press **Ctrl+F** in any list. The Find field appears.
2. Type part of a developer name, a display name or a repository name. The lists narrow down after a short pause, and NVDA announces how many matches were found, or "No matches".
3. Press **Down Arrow** or **Enter** to jump to the results.
4. Press **Escape** in the Find field to clear the search and show everything again.

A search for a developer also shows that developer's repositories, and a search for a repository shows the repository. Find also understands regular expressions, such as ^Git or tracker|report. A pattern that is too long or that could make the search very slow is refused with "Pattern rejected". If a search takes too long, it stops and announces the matches found so far.

### Display Format

Where repositories of several developers are mixed together (the All row, the New releases row and the Favorite tracker page), you can choose how they are named. Open the context menu on the All or New releases row, choose **Display format**, and pick **Developers and Repository** to hear owner/repository, or **Repository only** to hear just the repository name. The choice is remembered.

### Automatic Checks and Notifications

The add-on checks GitHub in the background. Use **Check every** to set how often: Off, 15 minutes, 30 minutes, 1 hour, 2 hours, 4 hours, 12 hours, 24 hours or 7 days. The default is 1 hour. After NVDA starts, the first background check waits at least 45 seconds. Repositories that have been quiet for a long time are asked less often in the background.

Use **Notify** to choose how a new release is announced:

- **Speech:** a beep, then NVDA reads for example "New release: owner/repository tag". A new repository is read as "New repository".
- **Beep:** two beeps, and three beeps when the release belongs to a favorite repository.
- **Off:** no announcement. The new label still appears in the lists.

If GitHub reports that you have made too many requests, the add-on pauses and tells you the time to try again, for example "Rate limit. Try after 14:30".

The **Token** field is optional. It holds a GitHub access token, which is shown hidden and is sent only to the GitHub API. A token that is not in a valid form is refused with "Not valid"; clear the field to remove the token.

### Check New Releases Now

Choose **Check new releases now** in the Menu, or press **Alt+C** in the tracker window, to check everything at once. Unlike the background checks, this asks every repository. While it works you hear a short beep every second or two. When it finishes, NVDA tells you the result: the new releases found, "No new releases", or the problem, such as "Rate limit" or "Check failed". If you follow nothing yet, you hear "Nothing tracked", and if a check is already running, "Already checking".

### Report Today

Report today lists the release notifications you received today, newest first, each with the repository, the tag, "(pre-release)" where it applies, and the time. If there are none, NVDA says "No releases today".

1. Open the Menu with a double tap and choose **Report today...**.
2. Move through the list. Press **Enter** or **Alt+D** to read the release notes.
3. Press **Alt+O** to open the release page in your browser.
4. Open the context menu to download the release files, copy links, or mute that repository.
5. Press Escape or choose Close to leave the report.

### Mark All Seen

Press **Alt+S** (Mark all seen) to clear the new label from everything at once. NVDA says "All seen".

### Remembered Settings

Everything you set up is saved and restored the next time NVDA starts: the developers, repositories and display names you follow, your favorites, the muted items, the check interval, the notification mode, the download folder, the token, the page you used last and the display format. The window also remembers the developer you were on when you closed it.

## Support Me

If this tool has made your life easier, consider fueling the next update with a small donation.

[![Support me](https://img.shields.io/badge/Donate-Support%20Me-blue?style=for-the-badge&logo=stripe)](https://buy.stripe.com/dRm9AU1xQ3Ds22N6VK1VK01)

Your support means the world. Let's build something great together

© 2026 Chai Chaimee NVDA Add-on Released under GNU GPL
