![NVDA Logo](https://www.nvaccess.org/files/nvda/documentation/userGuide/images/nvda.ico)

# GithubTracker

Never miss a release. GithubTracker is an NVDA add-on that follows developers and repositories on GitHub, tells you when something new is published, and lets you read the notes and download the files without leaving your keyboard.

**author:** chai chaimee

**url:** https://github.com/chaichaimee/GithubTracker

## Introduction

GithubTracker keeps watch over the GitHub projects you care about. You add a developer or a single repository, and the add-on checks for new releases in the background. When something new appears, NVDA can tell you by speech or by beeps.

Everything is in one window made of simple lists: developers, repositories, releases and files. From there you can read release notes, star your favorite projects, sort developers into groups, search, and download add-on packages or zip files.

The add-on requires NVDA 2025.1 or later and an internet connection.

## Hot Keys

The gesture can be changed in NVDA's Input Gestures dialog, under the GithubTracker category.

**Alt+Windows+G**

- Single Tap : Open the tracker window on the page you used last
- Double Tap : Open the GithubTracker menu
- Single Tap while the menu is open : Close the menu

### Keys in the tracker window

**Ctrl+Tab**

- Switch between Release tracker and Favorite tracker

**Ctrl+F**

- Open the Find field (from any of the lists)

**Ctrl+D**

- Add the selected repository to favorites, or remove it (Repositories, Releases or Files list)

**Ctrl+A**

- Select all developers (Developers list)

**Alt+G**

- Move the selected developers to a group

**Enter**

- Developers list : Go to the Repositories list
- Repositories or Releases list : Show details
- Files list : Download the file

**Delete**

- Developers list : Stop tracking the selected developer
- Repositories list on the Favorite tracker page : Remove the favorite
- Show group box : Delete the group shown

**Escape**

- Close the Find field when you are in it, otherwise close the window

### Buttons and settings

- Alt+A : Add
- Alt+E : Edit the display name
- Alt+R : Remove
- Alt+C : Check now
- Alt+D : Details
- Alt+O : Open page
- Alt+S : Mark all seen
- Alt+V : View
- Alt+P : Show group
- Alt+K : Check every
- Alt+N : Notify
- Alt+F : Download folder
- Alt+B : Browse
- Alt+T : Token

## Features

### The GithubTracker menu

Double tap Alt+Windows+G to open a short menu. Use Up and Down Arrow to move (the list wraps around), Enter to choose and Escape to close. The menu also closes by itself after 20 seconds without a key press, or when you move to another window.

- Release tracker... : Opens all your tracked projects
- Favorite tracker... : Opens only your starred repositories
- Report today... : Lists the releases found today
- Check new releases now : Checks everything immediately

### Adding a developer or a repository

You can follow a whole developer or just one repository. For example, type chaichaimee to follow a developer, or chaichaimee/GithubTracker (or its full GitHub address) to follow one repository.

1. Open the tracker with a single tap of Alt+Windows+G.
2. On the Release tracker page, press Alt+A.
3. Type or paste the address in the URL field.
4. If you wish, change the Display name. This is the name shown in the Developers list.
5. Press Enter. NVDA confirms what was added and checks it straight away.

- A developer brings in their own repositories, leaving out forks and archived ones. Up to the 100 most recently updated are read.
- A repository added by name is left out if it turns out to be a fork.
- Releases that already exist when you add something are not announced as new. You are told about what is published afterwards, including new repositories from a followed developer.
- If a group is being shown, a newly added developer joins that group.

### The Developers and Repositories lists

The Developers list begins with All and New releases, followed by your developers. Developers and repositories marked new come first, the latest ones on top.

Each repository line tells you its latest tag and its state, such as pre-release (with the stable tag when there is one), new, favorite, muted, no releases, waiting, or an error.

In the All and New releases views, open the context menu on a repository and choose Display format to show either the developer and repository name, or the repository name only.

### Reading releases

1. Select a developer in the Developers list.
2. Tab to the Repositories list and select a repository.
3. Tab to the Releases list to choose one of its 10 most recent releases.
4. Press Enter or Alt+D to read the tag, date and release notes.
5. In the details window, use Copy to copy the text, or press Escape to close it.

- Long release notes are shortened. Use Open page to read the full text on GitHub.
- Details on a repository shows its recent releases together. Details on a developer lists their repositories.
- Open page opens the release, repository or developer in your web browser.

### Downloading files

1. Select a repository, then a release.
2. Tab to the Files list. It shows the .nvda-addon and .zip files of the release, followed by the source code zip.
3. Select a file and press Enter.
4. NVDA says that it is downloading if the file takes more than a moment, and beeps when the download is complete.

Where known, each file is listed with its size and the system it is made for, for example Windows 64-bit.

- Files are saved to your Windows Downloads folder, unless you choose another with Download folder.
- A file with the same name in that folder is replaced.
- One download runs at a time.
- When GitHub provides a checksum, the downloaded file is verified against it.
- A downloaded add-on is not installed automatically.

### Favorites

Press Ctrl+D on a repository to star it. The Favorite tracker page shows only your starred repositories, and their new releases are announced first, with their own sound. Removing a favorite does not stop tracking the project.

### Groups

Groups help you organize developers. NVDA add-ons, Apps and Libraries are ready to use, and you can create your own.

1. Select one developer, or several, in the Developers list.
2. Press Alt+G.
3. Choose a group, No group, or New group... to create one.
4. Use the Show group box to display only the developers of one group.

To rename or delete a group, choose it in Show group and open the context menu. Deleting a group keeps its developers. Groups are managed on the Release tracker page.

### Find

1. Press Ctrl+F in one of the lists.
2. Type part of a developer or repository name. NVDA reports the number of matches.
3. Press Enter or Down Arrow to move to the results.
4. Return to the Find field and press Escape to show everything again.

Find ignores letter case. Regular expressions also work, for example \^nvda finds names that start with nvda. Patterns that could take too long are rejected.

### Checking for new releases

Use Check every to choose Off, 15 or 30 minutes, 1, 2, 4, 12 or 24 hours, or 7 days. The default is 1 hour. The first automatic check waits at least 45 seconds after NVDA starts.

Automatic checks ask about quiet repositories less often: one whose latest release is 31 to 180 days old is checked at most every 6 hours, and an older one, or one with no releases, at most every 24 hours.

Check now (Alt+C) checks everything at once. You hear short beeps while it works, then a summary.

### Notifications and muting

The Notify box controls how automatic checks tell you about news:

- Speech : A beep and a spoken message
- Beep : Beeps only, with an extra tone for a favorite
- Off : No alert

To silence one developer or repository, open its context menu and choose Mute notifications. It is still tracked and listed.

A new mark stays for 24 hours after the item is first listed in a window. Reading Details or opening the page clears it for that repository, and Mark all seen clears everything.

### Report today

1. Double tap Alt+Windows+G and choose Report today...
2. Move through the releases found today. Each line shows the repository, tag, time and group.
3. Press Enter for the release notes, or open the context menu to download, open pages, copy links or mute.

The list is arranged by group, newest first within each group.

### Context menus

Press the Applications key, Shift+F10 or right click to get actions for the current item.

- Developer : Add, Edit, Move to group, Delete, Mute notifications, Open page, Copy URL
- Repository : Favorites, Mute notifications, download, copy links, open GitHub pages
- Release : Open release page, download and copy links
- File : Download, Copy download URL
- All or New releases : Add and group actions

A repository that comes from a followed developer cannot be removed on its own. Remove the developer instead, or mute the repository.

### GitHub token

GitHub limits how many requests can be made without signing in. If NVDA reports a rate limit, a personal access token raises that limit.

1. Create a personal access token in your GitHub account.
2. In the tracker window, press Alt+T.
3. Paste the token and Tab away from the field to save it.
4. To remove it, clear the field and Tab away.

The token is hidden on screen, but it is saved as plain text in the add-on's settings file, so do not share that file.

### Where your data is kept

Your settings, lists and history are stored in the ChaiChaimee\GithubTracker folder inside your NVDA user configuration folder.

## Support Me

If this tool has made your life easier, consider fueling the next update with a small donation.

[![Support me](https://img.shields.io/badge/Donate-Support%20Me-blue?style=for-the-badge&logo=stripe)](https://buy.stripe.com/dRm9AU1xQ3Ds22N6VK1VK01)

Your support means the world. Let's build something great together

© 2026 Chai Chaimee NVDA Add-on Released under GNU GPL
