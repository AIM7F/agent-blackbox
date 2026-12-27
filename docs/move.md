# 换电脑继续工作

[English](#english) · [安装指南](install.zh-CN.md)

**工程文件用来继续开发，JSON 用来带走摘要。** 新电脑会从头记录版本。原时间线、会话、协作队列和授权不会随摘要迁移。

**只是换目录？** 在侧栏**切换工程**，核对账号和完整路径。已有工程直接选中。搬到新位置后用**添加工程**单独保护。无法核对原工程或记录库时，请保留原件，别用同名目录覆盖。

### 旧电脑

1. **先保存草稿和文件。** 交接草稿请先点**保存文本**。若显示旧草稿，先**复制旧稿**并另存。保存编辑、暂停协作、等写入完成。核对要带走的工程文件。原目录丢失时，可在**时间线**选版本，点**另存为新工程副本**，核对并**确认创建副本**。从其他备份补齐媒体、大文件等跳过项。
2. **按需带走进度。** 在**恢复与交接 → 恢复工作**展开**在其他工程中复用**，只剩存档时展开**另存为 JSON**。点**导出 JSON**，核对全文，保存到工程、账号目录和记录库以外。JSON 可能含有从草稿中删掉的内容。只要改过的文字就跳过这一步。
3. **保留原件。** 从托盘**完全退出**。仍在保存时选**继续等待**，无法确认时选**返回检查**。写入和退出完成后，另行备份完整记录库，保留旧机的 `UserData`。用私人存储转移已检查的工程文件和摘要，排除账号配置、密码、密钥和登录令牌。

### 新电脑

1. 在 **Windows x64** 上安装，或把原始便携 ZIP 完整解压到新的本机私人 NTFS 文件夹。盘符和工程路径可以不同。无编程代理也能离线保护文件。
2. 把工程放到独立目录，点**选择工程文件夹 → 开始保护**。在**时间线**核对关键文件。
3. 如有 JSON，打开**恢复与交接 → 恢复工作 → 在其他工程中复用 → 导入 JSON**，核对目标和预览后确认。导入只新增一条备注，请保留原文件。只有文字时，可把核对过的部分填入**补充工程说明**。

需要代理时，在新机通过代理自己的软件登录，再核对账号、启动权限和网络设置。跨电脑直接搬迁整个记录库尚未验证。

## English

[Install on Windows](install.md)

**Project files carry your code. JSON carries a summary.** The new computer starts a fresh timeline. Original sessions, queues and approvals stay behind.

**Only switching folders?** Use **Switch project** in the sidebar to check the account and full path. Select an existing project directly. Use **Add project** to protect a new location separately. If the original project or library cannot be verified, keep it intact. Avoid overwriting it with a same-name folder.

### Original computer

1. **Save drafts and files.** Choose **Save text** for a handoff draft. For an old draft, use **Copy old draft** and save it privately. Save edits, pause team runs and wait for writes to finish. Check the files you plan to transfer. If the original folder is missing, pick a version in **Timeline**, choose **Save a new project copy**, review it and click **Create copy**. Recover skipped media and large files from other backups.
2. **Bring context if needed.** Under **Recovery & handoff → Recover work**, expand **Transfer between projects**, or **Save as JSON** for saved records only. Choose **Export JSON**, review the full contents and save outside projects, account folders and the library. JSON may include material you removed from the draft. Skip this step if you only need the edited text.
3. **Keep the originals.** Choose **Quit** from the tray. Select **Keep waiting** while saving or **Go back** if the last save is uncertain. Once saving and shutdown finish, back up the complete library separately. Keep the original `UserData` intact. Transfer the reviewed files and summary on private storage. Leave out account settings, passwords, keys and login tokens.

### New computer

1. On **Windows x64**, install the app or extract the entire original portable ZIP to a new private local NTFS folder. Drive letters and project paths can differ. File protection works offline without a coding agent.
2. Put the project in its own folder. Click **Choose project folder → Start protection**. Check your key files in **Timeline**.
3. For JSON, choose **Recovery & handoff → Recover work → Transfer between projects → Import JSON**. Check the destination and preview before confirming. Import adds one note. Keep the original file. For text alone, add the reviewed parts under **Edit project notes**.

When you need an agent, sign in through its own app on the new computer. Verify the account, launch permissions and network settings. Moving an entire library between computers remains unverified.
