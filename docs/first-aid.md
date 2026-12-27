# Agent Blackbox · Windows

[English](#windows-first-aid)

## Windows 急救卡

**怕覆盖现有文件？** 在 **时间线 → 工程版本** 选一个版本，点 **另存为新工程副本**。可以先在新目录里检查文件，原工程保持不动。

### 找不到工程

- **刚换电脑** → [用原始安装包重新安装或解压](move.md)，先保护带来的工程文件，再导入摘要。旧机的 `UserData` 请原样保留。
- **列表空了** → 核对 Windows 用户和打开的程序。安装版和便携版各有记录库。已归档的工程可在 **设置 → 工程管理 → 取消归档** 找回。
- **原目录没了** → 在**恢复工作**里核对最后保存的摘要。若只剩存档，先复制文本，当前文件和任务进度需要另行确认。无法核实存档时，请保留记录库，查找配套的备份。
- **需要找回代码** → 在时间线选一个版本，点 **浏览全部文件** 核对。点 **另存为新工程副本**，选工程、账号目录和记录库之外的私人文件夹，点 **确认创建副本**。看到 **已保存工程副本** 后，用 **添加工程** 保护新副本。跳过的文件需从其他备份找回。

### 恢复错了文件，或想退回上一个工程版本

1. 先把未保存的编辑另存一份，暂停其他写入。在 **时间线** 选误操作之前的 **恢复前备份**、**合并前备份** 或目标时间的版本。
2. 点 **比较与恢复**。只还原一个文件时，先清空筛选，取消勾选 **选择全部文件**，再勾选目标。筛选会隐藏已选项。
3. 点 **恢复**。核对目录、数量和删除项，确认无误再点 **备份并恢复**。

### 磁盘快满，结果尚未保存

**保持程序打开，别重新启动任务。** 在 **设置** 找到 **本机历史记录**。给记录库和工程所在磁盘腾出空间，保留记录库全部文件。等未保存提示消失，再点 **保存版本**，检查 **上次成功保存** 和时间线。

### 编程代理突然停止

- 在 **工程总览** 展开中断的任务，查看错误和已改文件。解决原因后点 **重试**。如果已暂停，先点 **继续保护**，再点 **继续协作**。
- 原对话丢失时，点 **恢复工作 → 继续原会话 → 打开原生会话**。没有这个选项或打不开时，核对内容后 **复制摘要** 到新对话。摘要只能补充背景。

### 权限不足或账号失效

代理登录失效时，在原代理里重新登录，核对 **设置 → 编程代理** 的启动权限。便携版打不开时，请用最初的 Windows 用户，检查是否完整解压到了本地 NTFS 磁盘。不要放宽权限或覆盖 `UserData`。

### 备份、升级或卸载

等保存完成，暂停协作，从系统托盘选 **完全退出**。将工程和完整记录库分别备份到私人存储。便携版需保留整个 `UserData`，切勿分享。

- **便携版** → 新版先解压到空目录，备份旧 `App` 后只替换 `App`。卸载也只移除 `App`。
- **安装版** → 用原 Windows 用户升级。卸载时打开 **Windows 设置 → 应用 → 已安装的应用**。

升级后核对工程和最近的保存记录。**软件降级和跨用户、跨电脑迁移记录库均未验证。** 保留原件，别用旧版程序试开唯一的记录库。

---

## Windows first aid

**Worried about overwriting files?** Choose a version in **Timeline → Versions** and click **Save a new project copy**. Inspect the copy in its own folder while the original stays untouched.

### My project disappeared

- **New computer** → [Install or extract a fresh copy](move.md#english). Protect your transferred project files first, then import the summary. Keep `UserData` intact on the original computer.
- **Empty list** → Check the Windows user and which app you opened. Setup and portable have separate libraries. For an archived project, use **Settings → Manage projects → Unarchive**.
- **Missing folder** → In **Timeline**, pick a version and **Browse all files**. Choose **Save a new project copy** and select a private folder outside projects, account folders and the library. Click **Create copy**. After **Project copy saved**, use **Add project** to protect it. Recover skipped files from another backup.

If the project has moved, open **Recovery & handoff → Recover work**. A saved brief shows the last recorded context when it can be verified. Check the goal, copy the text, and save a separate project copy if needed. Current files and team progress are unknown. If the archive cannot be verified, preserve it and use a matching backup.

### I restored the wrong file or need an earlier project version

1. Save open edits separately and pause other writes. In **Timeline**, choose the matching **Pre-restore backup**, **Pre-integration backup** or earlier version.
2. Click **Compare & restore**. For one file, clear the filter, untick **Select all files**, then tick just that file. Filters can hide selected files.
3. Click **Restore**. Check the folder, count and every deletion before choosing **Back up and restore**.

### Disk almost full or save pending

**Keep the app open. Avoid starting a duplicate task.** Find **Local history** in **Settings**. Free space on the history and project drives, keeping all library files together. Wait for the pending warning to clear. Click **Save version**, then check **Last saved** and the timeline.

### My coding agent stopped

- In **Overview**, expand the interrupted task. Check the error and changed files. Once resolved, choose **Retry**. If paused, choose **Resume protection** before **Resume run**.
- For a lost conversation, try **Recover work → Resume session → Open native session**. If unavailable or unsuccessful, review the summary and use **Copy summary** in a new conversation. It provides context only.

### Access denied or signed out

Sign back in through the original agent. Check launch permissions in **Settings → Coding agents**. If the portable app refuses to open, check the original Windows user and full extraction to local NTFS storage. Keep permissions intact and preserve `UserData`.

### Back up, upgrade or remove

Wait for saves to finish, pause team runs and **Quit** from the system tray. Back up the project and the complete library separately to private storage. Keep the whole portable `UserData` folder private.

- **Portable** → Extract the update to an empty folder. Back up the old `App`, then replace only `App`. To uninstall, remove only `App`.
- **Setup** → Upgrade as the original Windows user. Uninstall through **Windows Settings → Apps → Installed apps**.

After upgrading, check your projects and latest saves. **Downgrades and library transfers between users or computers are unverified.** Keep the original safe. Never test a downgrade on your only library.
