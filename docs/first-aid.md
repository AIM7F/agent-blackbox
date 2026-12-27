# Agent Blackbox · Windows

[English](#windows-first-aid)

## Windows 急救卡

**怕覆盖现有文件？** 在 **时间线 → 工程版本** 选一个版本，点 **另存为新工程副本**。可以先在新目录里检查文件，原工程保持不动。

**保护状态待确认？** 先点**重试刷新**，核对来源、路径和上次成功保存。切勿重复添加工程。文件和会话的状态分别核对。

### 找不到工程

- **刚换电脑** → [用原始安装包重新安装或解压](move.md)，先保护带来的工程文件，再导入摘要。导入只保存摘录。请保留原 JSON 和旧机的 `UserData`。
- **列表空了** → 核对 Windows 用户和打开的程序。安装版和便携版各有记录库。已归档的工程可在 **设置 → 工程管理 → 取消归档** 找回。
- **换了位置或有同名工程** → 在侧栏**切换工程**，核对账号和完整路径。新位置用**添加工程**单独保护。在**恢复工作**中看到存档摘要时，可以先复制。当前文件和协作进度还需核实。
- **记录库与工程或账号对不上** → 保留原件，找回匹配的完整备份。别覆盖记录库或拼接不同工程的文件。
- **需要找回代码** → 在时间线选一个版本，点 **浏览全部文件** 核对。点 **另存为新工程副本**，选工程、账号目录和记录库之外的私人文件夹，点 **确认创建副本**。看到 **已保存工程副本** 后，用 **添加工程** 保护新副本。跳过的文件需从其他备份找回。

### 恢复错了文件，或想退回上一个工程版本

1. 先把未保存的编辑另存一份，暂停其他写入。在 **时间线** 选误操作之前的 **恢复前备份**、**合并前备份** 或目标时间的版本。
2. 点 **比较与恢复**。只还原一个文件时，先清空筛选，取消勾选 **选择全部文件**，再勾选目标。筛选会隐藏已选项。
3. 点 **恢复** 先看清单。核对来源目录、环境、版本、数量和删除项，确认无误再点 **备份并恢复**。

**上次恢复可能没完成？** 先别重复恢复。暂停写入，另存新修改，检查磁盘空间和权限。从时间线把操作前的备份**另存为新工程副本**再核对。

### 磁盘快满，结果尚未保存

**保持程序打开，别重新启动任务。** 在 **设置 → 本机历史记录** 找到记录库。给记录库和工程所在的磁盘腾出空间，保留记录库全部文件。

- **第一次保护失败**。如果还在选目录窗口，重新选择工程并点 **开始保护**。如果已在总览中，看到 **继续保护** 就点它。核对 **保护中**、**上次成功保存** 和时间线。手动存一版不能恢复已暂停的自动保护。
- **协作结果尚未保存**。回到原工程的 **工程总览**，保持窗口可见，等该任务的 **尚未保存** 消失。多个工程请分别查看。然后点 **保存版本**，核对时间线。
- **无法判断是否写入**。系统无法查询剩余容量时也可能显示保存警告。先在资源管理器中核对空间，检查最新时间线和关键文件。

### 上次恢复已保存，后续改动还没保存

**不必重复恢复或合并。** 先另存编辑器中尚未写出的内容，再关闭可能占用这些文件的编辑器或同步软件，回到本程序点 **保存版本**。核对时间线和“最近保存”。不要按文件名前缀批量删除暂存文件。

若刚调整过排除范围，确认是否意外排除了这次恢复的文件。保留有意设置的隐私规则。仍有警告时，请把重要修改另存到安全位置，保留原目录和记录库。

如果提示上次操作可能只完成了一部分，先保留当前目录，在时间线选操作前的备份，点 **另存为新工程副本**。核对新旧文件后再决定使用哪一份。

### 交接时目录变了

看到 **查看旧草稿（只读）** 时，先 **复制旧稿** 并另存，确认保留后再 **放弃旧稿**。旧稿只留在本页。下方 **保存文本** 保存的是新摘要。

### 编程代理突然停止

- 在 **工程总览** 展开中断的任务，查看错误和已改文件。解决原因后点 **重试**。如果已暂停，先点 **继续保护**，再点 **继续协作**。
- 原对话丢失时，点 **恢复工作 → 继续原会话 → 打开原生会话**。没有这个选项或打不开时，核对内容后 **复制摘要** 到新对话。摘要只能补充背景。

### 权限不足或账号失效

代理登录失效时，在原代理里重新登录，核对 **设置 → 编程代理** 的启动权限。便携版打不开时，请用最初的 Windows 用户，检查是否完整解压到了本地 NTFS 磁盘。不要放宽权限或覆盖 `UserData`。

### 备份、升级或卸载

先保存编辑和草稿，暂停协作，从托盘选 **完全退出**。仍在写入时选 **继续等待**。最后一次保存无法确认时，选 **返回检查** 核对时间线。若选了 **仍然退出**，最后的变动可能漏记，切勿立即移动或覆盖记录库。

确认保存和退出完成，再将工程和完整记录库分别备份到私人存储。便携版需保留整个 `UserData`，切勿分享。

- **便携版** → 新版先解压到空目录，备份旧 `App` 后只替换 `App`。卸载也只移除 `App`。
- **安装版** → 用原 Windows 用户升级。卸载时打开 **Windows 设置 → 应用 → 已安装的应用**。

升级后核对工程和最近的保存记录。**软件降级和跨用户、跨电脑迁移记录库均未验证。** 保留原件，别用旧版程序试开唯一的记录库。

---

## Windows first aid

**Worried about overwriting files?** Choose a version in **Timeline → Versions** and click **Save a new project copy**. Inspect the copy in its own folder while the original stays untouched.

**Protection unconfirmed?** Select **Retry refresh**. Check the source, path and last save before adding anything again. Check file and session coverage separately.

### My project disappeared

- **New computer** → [Install or extract a fresh copy](move.md#english). Protect your transferred project files first, then import the summary. The import stores only an excerpt. Keep the original JSON and leave `UserData` intact on the original computer.
- **Empty list** → Check the Windows user and which app you opened. Setup and portable have separate libraries. For an archived project, use **Settings → Manage projects → Unarchive**.
- **Missing folder** → In **Timeline**, pick a version and **Browse all files**. Choose **Save a new project copy** and select a private folder outside projects, account folders and the library. Click **Create copy**. After **Project copy saved**, use **Add project** to protect it. Recover skipped files from another backup.

- **Moved or same-name project** → Use **Switch project** to check the account and full path. Protect a new location with **Add project**. Under **Recover work**, copy the saved summary if available. Current files and team progress still need checking.
- **Library does not match the project or account** → Keep the original intact and find the matching complete backup. Avoid overwriting the library or combining records from different projects.

### I restored the wrong file or need an earlier project version

1. Save open edits separately and pause other writes. In **Timeline**, choose the matching **Pre-restore backup**, **Pre-integration backup** or earlier version.
2. Click **Compare & restore**. For one file, clear the filter, untick **Select all files**, then tick just that file. Filters can hide selected files.
3. Click **Restore** for a final check. Verify the source folder, profile, version, count and every deletion before choosing **Back up and restore**.

**Previous restore may be incomplete?** Avoid repeating it. Pause writes and save new edits separately. Check disk space and permissions. In Timeline, select the backup made before the operation, then **Save a new project copy** for inspection.

### Disk almost full or save pending

**Keep the app open. Avoid starting a duplicate task.** Find **Local history** in **Settings**. Free space on the history and project drives, keeping the library intact.

- **First save failed.** If the folder picker is open, select the project and choose **Start protection** again. If the project appears in Overview, choose **Resume protection** when offered. Check **Protected**, **Last saved** and the timeline. A manual save alone leaves paused protection paused.
- **Team result pending.** Return to the original project’s **Overview**. Keep the window visible until **Save pending** clears for that task. Check each affected project separately. Choose **Save version** and check the timeline.
- **Uncertain save status.** The app can also show a save warning when the system cannot report free space. Check space in File Explorer, then inspect the latest version and key files.

### The last restore was saved but later edits are waiting

**Do not repeat the restore or merge.** Save unsaved edits separately and close the program holding the files. Choose **Save version**, then check the timeline and last save. Never delete files by the staging prefix.

If you recently changed exclusions, check whether you excluded a file involved in the restore by mistake. Keep intentional privacy rules in place. If the message persists, save important edits separately and keep the folder and library intact.

If the warning says a write may be incomplete, keep the working folder. Select the pre-operation backup in Timeline and choose **Save a new project copy**. Compare both folders before choosing which one to use.

### Folder changed during handoff

If you see **View old draft (read-only)**, choose **Copy old draft** and save it privately before **Discard old draft**. The old draft stays on this page only. **Save text** below saves the new summary.

### My coding agent stopped

- In **Overview**, expand the interrupted task. Check the error and changed files. Once resolved, choose **Retry**. If paused, choose **Resume protection** before **Resume run**.
- For a lost conversation, try **Recover work → Resume session → Open native session**. If unavailable or unsuccessful, review the summary and use **Copy summary** in a new conversation. It provides context only.

### Access denied or signed out

Sign back in through the original agent. Check launch permissions in **Settings → Coding agents**. If the portable app refuses to open, check the original Windows user and full extraction to local NTFS storage. Keep permissions intact and preserve `UserData`.

### Back up, upgrade or remove

Save edits and drafts, pause team runs and choose **Quit** from the tray. Choose **Keep waiting** while saving. If the last save is uncertain, choose **Go back** and check the timeline. **Quit anyway** may miss recent changes. Avoid moving or overwriting the library immediately.

Once saving and shutdown finish, back up the project and the complete library separately to private storage. Keep the whole portable `UserData` folder private.

- **Portable** → Extract the update to an empty folder. Back up the old `App`, then replace only `App`. To uninstall, remove only `App`.
- **Setup** → Upgrade as the original Windows user. Uninstall through **Windows Settings → Apps → Installed apps**.

After upgrading, check your projects and latest saves. **Downgrades and library transfers between users or computers are unverified.** Keep the original safe. Never test a downgrade on your only library.
