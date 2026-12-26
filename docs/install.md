# Install or remove Agent Blackbox on Windows

[简体中文](install.zh-CN.md) · [First project and recovery](guide.md)

Use **Windows x64**. Both editions include the desktop and Python runtime. Local file protection needs no separate development tools, agent sign-in or paid API.

| Choose | Best when | Where records live |
| --- | --- | --- |
| **Setup** | You want Start menu access and optional launch at sign-in. | In the current Windows user's app data. |
| **Standalone ZIP** | You want to keep the app and library on a private local drive such as D. | In `UserData` next to the extracted `App` folder. |

Only use a build from a trusted source. Check any supplied checksum against the release information. If Windows cannot verify the publisher or the file looks unfamiliar, stop and verify its origin. Leave Windows security protections enabled.

Allow **at least 2 GiB free** on the chosen drive to start, more for large projects or collaboration. The history store budgets a **512 MiB safety reserve** in addition to space for writes. This reserve is not the space needed to install. Windows and agents can also need space on the system drive. If saving pauses for low space, free space and check for a new successful save before relying on protection.

## Setup

1. Open the x64 file ending in `-Setup.exe` under the Windows account that will use the app. Installation is per user.
2. Open **Agent Blackbox** from Start. **Settings → Open at sign-in** is optional.
3. Check **Settings → Privacy & coverage** for your library location. Keep this folder private.

## Standalone ZIP on D (portable edition)

1. Select the **standalone Windows ZIP** ending in `-x64-Portable.zip`. In File Explorer, choose **Extract All**. Use a private, writable, local NTFS folder outside your projects. Avoid shared, cloud-synced or network folders.
2. Open the extracted **Agent Blackbox** folder. Start `App\Agent Blackbox.exe` there. For a ZIP extracted at the root of D, the complete path is `D:\Agent Blackbox\App\Agent Blackbox.exe`. Keep the folder layout intact. Never run the app inside the ZIP.
3. Let the app create `UserData` on first launch. Check that **Settings → Privacy & coverage** points into `UserData\Library`. Launch at sign-in is disabled in this edition. Open the same executable each time.

The standalone library belongs to its original Windows user. **Never overwrite or share `UserData`**, including inside a ZIP of the extracted folder. It can contain private source, notes, recorded activity and working copies. If startup rejects the folder, check the original Windows account, complete extraction and local NTFS location. Leave existing records intact. Use a fresh extraction in a different folder for another user.

## Check the first save

Click **Choose project folder**, select your code folder and click **Start protection**. Wait for **Protected** and a **Last saved** time. Check **Timeline → Versions** for your files. Claude Code and Google Antigravity CLI launches are disabled by default. You can keep them disabled for offline protection.

## Upgrade, switch editions or uninstall

First pause active team runs, note the library location and **Quit** from the system tray. Closing the window may leave protection running. Back up the entire closed library and the project files to private storage. A handoff summary cannot restore file contents.

- **Upgrade Setup** under the same Windows user. After reopening, check the library location, projects and latest saves.
- **Upgrade the standalone edition** by extracting the new ZIP into a separate, empty folder. Keep the previous `App` as a backup and replace only that folder with the new `App` in the original layout. Leave `UserData` untouched.
- **Switch editions** only after quitting the other copy. Setup and standalone use separate libraries. If the project list appears empty, check which edition and Windows user opened it before creating another copy.
- **Remove Setup** through **Windows Settings → Apps → Installed apps → Agent Blackbox → Uninstall**. The installer is configured to retain local records. Keep the backup until you have verified the retained history.
- **Remove the standalone edition** by removing only its `App` folder after quitting. Preserve `UserData` and your projects. The standalone edition has no uninstall entry.
