"""Only known, actionable text crosses the service boundary. No raw provider exceptions."""
from __future__ import annotations

import errno
import sqlite3


MESSAGES = {
    "task_changed": ("任务状态或负责人已变化。未执行这次操作，请查看最新进度后重新选择。",
                     "The task status or owner changed. No action was taken. Check progress and choose again."),
    "snapshot_invalid": ("这个版本的文件清单或内容未通过完整性核对，已停止操作。请保留记录库，尝试其他版本。",
                         "This version’s file list or contents could not be verified. Keep the library and try another version."),
    "snapshot_alias": ("有文件与文件夹重名，或名称只相差大小写。已停止原地恢复。请将版本另存为新工程副本，核对后再取回需要的文件。",
                       "File and folder names conflict or differ only by case. Restore in place is blocked. Save a new copy and check the files you need."),
    "rescue_unavailable": ("此版本无法通过完整性核对。请保留历史库，尝试其他版本。",
                           "This version could not be verified. Keep your library and try another version."),
    "rescue_destination": ("请另选本机文件夹，避开工程、账号目录和历史库。已有文件不会被覆盖。",
                           "Choose a local folder outside projects, account folders and the history library. Existing files are kept."),
    "rescue_stale": ("保存位置或版本已变化，或预览已过期。请重新选择并核对。",
                     "The folder or version changed, or the preview expired. Choose the folder and review again."),
    "rescue_empty": ("这个版本没有已保存的文件。请尝试其他版本。",
                     "No files were saved in this version. Try another version."),
    "rescue_incomplete": ("副本没有写完。请检查带 .incomplete 的文件夹、权限与可用空间后重试。原始记录仍在。",
                          "The copy is incomplete. Check the .incomplete folder, permissions and free space. Your original history is retained."),
    "storage_low": ("历史记录所在磁盘可用空间不足 1 GiB，可能无法保存新版本。请先释放空间。", "The history drive has less than 1 GiB free. Free up space before the next save."),
    "storage_full": ("空间不足，已暂停写入。请释放空间或选择其他磁盘，已有记录仍会保留。", "Free up space or use another drive. Writes have paused and saved history is retained."),
    "route_unavailable": ("未能核对指定连接，本次没有启动代理。请检查连接后再试。", "The required connection could not be verified. This agent was not started."),
    "unsupported_session": ("此代理暂不支持关联或恢复原生会话。可使用工程摘要继续工作。", "Use a project brief with this agent. Native transcript linking and resume are not available."),
    "agent_blocked": ("此代理的启动权限已关闭。仍可使用本地记录和导出。", "This agent is disabled. Local history and export remain available."),
    "invalid_directory": ("请选择可用的本机文件夹。", "Choose an existing folder on this computer."),
    "private_folder": ("这里可能存放账号、密钥或内部记录。请改选工程源文件夹。", "This folder may contain credentials or private logs. Select the source project instead."),
    "linked_folder": ("请直接选择原始文件夹，避开链接和挂载点。", "Select the original folder, outside links and junctions."),
    "broad_folder": ("请选择具体的工程文件夹。磁盘根目录和个人目录范围过大。", "Choose the project folder itself, below your home or drive root."),
    "overlap": ("工程、账号目录和保护库需要分开存放。请选择其他文件夹。", "Choose a folder separate from the archive and account directories."),
    "project_overlap": ("这个文件夹与已登记的工程存在上下级关系。请选择独立的工程目录。已有记录仍可查看，也可从时间线另存到独立目录。", "This folder is inside or contains another registered project. Choose a separate folder. Saved versions remain available and can be copied out from the timeline."),
    "root_changed": ("原工程已移走或被替换。可在时间线中另存已保护的版本，或将新位置添加为独立工程。", "The project moved or was replaced. Save a new copy from Timeline or add the new location separately."),
    "unknown_project": ("找不到此工程，请重新选择。", "Select an existing project."),
    "paused": ("请先继续保护这个工程。", "Resume protection for this project first."),
    "applied_sync_pending": (
        "所选文件已写入，安全备份已保存，但记录列表可能尚未更新。请先核对工程和时间线，检查磁盘空间与权限。不要重复写入。",
        "The selected files and safety backup were saved. The history list may be out of date. "
        "Check the project, timeline, disk space and permissions before any further changes. Do not repeat the write."),
    "cleanup_pending": (
        "上次恢复或合并已写入并备份。暂存文件被占用，后续改动尚未保存。请关闭占用程序后点「保存版本」，不要重复上次操作。",
        "The previous restore or merge and its backup were saved. Later edits are still unsaved. "
        "Close programs holding the files and choose Save version. Do not repeat the previous operation."),
    "readonly_file": ("所选文件中有只读文件，本次未写入。请核对文件属性后返回比较，重新比较。",
                      "A selected file is read-only. No files were changed. Check its properties and compare again."),
    "pending_recovery": (
        "上次操作可能只完成了一部分。请暂停其他写入，另存新改动，检查工程和记录库的空间与权限。在时间线选择操作前的备份，点「另存为新工程副本」。请勿重复恢复。",
        "The last operation may be incomplete. Pause other writes and save new edits separately. "
        "Check free space and permissions for the project and library. In Timeline, select the backup "
        "from before the operation and choose Save a new project copy. Avoid repeating the restore."),
    "invalid_profile": ("请选择这个代理已登记的独立环境。", "Choose a registered environment for this agent."),
    "profile_changed": ("当前账号目录与登记时不同。请切回原环境，或单独添加新环境。", "The account directory changed. Use the original environment or add the new one separately."),
    "profile_used": ("这个环境仍与工程或任务关联。请先保留它，以免丢失恢复路径。", "A project or task still uses this environment. Keep it available for recovery."),
    "profile_duplicate": ("该目录或名称已登记，请使用现有环境。", "This folder or name is already registered. Use the existing environment."),
    "default_profile_alias": (
        "默认环境指向已登记的账号目录。请明确选择对应的具名环境。添加工程时还需重新选择文件夹。",
        "The default points to a registered account folder. Choose its named environment. When adding a project, select the folder again."),
    "project_profile_alias": (
        "此工程已有不同的环境绑定。请切回原环境，在工程列表中打开原记录。也可选用独立的账号目录。",
        "This project has a different environment on record. Switch back and open the original project, or use a separate account folder."),
    "project_archived": (
        "此工程已归档，未恢复监控。请在「设置 → 工程管理」核对工程和账号，再点「取消归档」。",
        "This project stays archived. In Settings → Manage projects, check the project and account, then choose Unarchive."),
    "project_session_paused": (
        "此工程已暂停并关联了以前的会话。请打开原工程，核对会话后在总览点「继续保护」。",
        "This paused project has a linked session. Open the existing project, check the session, then choose Resume protection in Overview."),
    "profile_inside_workspace": ("请把账号配置目录和工作目录分开。", "Keep account profiles outside workspaces."),
    "gemini_home_required": ("请选择包含 .gemini 文件夹的目录。", "Choose the home directory containing .gemini."),
    "account_switch": ("同一代理每次协作只能选择一个账号环境。", "Select one account environment per provider for this run."),
    "agent_unavailable": ("未找到这个代理。可以先使用本地保护，安装官方客户端后重试。", "This agent was not found. Local protection works now. Install the official CLI to run it."),
    "invalid_session_file": ("请选择这个工程的原始会话日志。", "Select a session log from this project."),
    "session_invalid": ("无法核对日志的工程、账号或格式。请重新选择对应的会话文件。", "The log's project, environment or format could not be verified. Choose the matching session file."),
    "session_changed": ("会话文件发生变化，请重新选择并确认。", "The selected session file changed. Select it again to confirm."),
    "session_too_large": ("会话文件太大，请选择较小的原始会话。", "This log is too large. Select a smaller session."),
    "session_missing": ("找不到已连接的日志。已保存的记录仍可生成恢复材料。", "The linked log is missing. Saved records remain available for recovery."),
    "native_unavailable": ("无法核验原生会话。请使用恢复材料在新会话中继续。", "The original session could not be verified. Continue in a new session with the recovery packet."),
    "history_plan_changed": ("旧任务的计划与摘要不再一致。请新建协作并重新核对需求，原记录会保留。",
                             "The saved plan and summary no longer match. Start a new run and check the request. The original record is preserved."),
    "history_review": ("请重新核对旧任务的摘要和接收者，或新建协作。", "Review this older run’s summary and recipients again, or start a new run."),
    "unsafe_text": ("内容可能含有密钥或密码。请移除敏感信息后再试。", "Remove possible credentials from this text and try again."),
    "empty_text": ("请先填写内容。", "Enter some text first."),
    "too_large": ("内容过长，请缩短后再试。", "Shorten the text and try again."),
    "nothing_selected": ("请先选择要处理的文件。", "Select at least one file."),
    "confirmation": ("请先核对影响范围并确认这项操作。", "Review the affected items and confirm first."),
    "stale": ("文件已发生变化。请刷新差异，再次核对后重试。", "Files changed. Refresh the comparison, review the changes and try again."),
    "active_run": ("请先暂停或停止正在执行的协作任务。", "Pause or stop the active collaboration first."),
    "export_destination": ("请保存到受保护工程、账号目录和历史库以外的本机文件夹，避免交接材料被再次收录。",
                           "Choose a local folder outside protected projects, account folders and the history library to avoid capturing the handoff again."),
    "export_exists": ("文件已存在。请换一个新名称，原文件会保留。", "Choose a new name to keep the existing file."),
    "invalid_packet": ("无法读取这份交接文件。请选择有效的 Agent Blackbox 交接包。", "Choose a valid Agent Blackbox handoff file."),
    "reassign_required": ("先前的自动改派已暂停。请核对任务，重试原代理或确认新的负责人。",
                          "An earlier reassignment was paused. Retry the original agent or confirm a new assignee."),
    "partial_integration": ("部分文件已合并。为保留这些修改，只能重新审查现有成果。",
                            "Some changes are already merged. To preserve them, review the existing work again."),
    "invalid_run": ("任务状态已变化，或仍需独立审查。请刷新任务进度。", "The task changed or still needs review. Refresh its progress."),
    "workspace_moved": ("无法核对原任务目录。旧记录已保留，请从当前工程新建协作。", "The previous work folder could not be verified. Your record is preserved. Start a new run in this project."),
    "history_mismatch": ("无法确认历史记录属于当前工程和账号。已停止读取与恢复，请核对原记录库。",
                         "The history could not be matched to this project and account. Check the original library before restoring."),
    "review_drift": ("审查后工程文件有变化。原提案已保留，请按当前工程重新发起协作，或在核对并还原变动后重新比较。",
                     "Project files changed after review. Your proposal is saved. Start from the current files or compare again once the reviewed state is restored."),
    "invalid_scope": ("无法核对本次分工，请重新选择。", "Select the scope of this run again."),
    "invalid_request": ("无法处理这项操作。请检查选择并重试。", "Check your selection and try again."),
    "storage": ("保存未完成。请检查文件权限和可用空间后重试。", "Could not save. Check permissions and free disk space, then retry."),
    "protection": ("保护暂时中断。请检查原工程目录是否可读，再继续保护。", "Protection is interrupted. Check that the original folder is readable and resume."),
    "unavailable": ("操作未完成。请检查本地文件夹后重试。", "Could not finish this action. Check the local folder and try again."),
}


def message(key: str, language: str) -> str:
    return MESSAGES.get(key, MESSAGES["unavailable"])[int(language == "en")]


def code_for(error: Exception, method="") -> str:
    if (getattr(error, "errno", None) == errno.ENOSPC
            or getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL):
        return "storage_full"
    detail = str(error)
    if isinstance(error, PermissionError) and detail == "This file is read-only. No changes were applied.":
        return "readonly_file"
    if detail in MESSAGES:
        return detail
    if method in {"inspect_packet", "import_packet"}:
        return "invalid_packet"
    if method in {"link_session", "resume_session"}:
        return "session_invalid"
    if method in {"restore", "integrate", "diff", "preview", "proposal_preview"} and isinstance(error, ValueError):
        return "stale"
    if method in {"control", "proposals", "start", "handoff", "workspace_path"}:
        return "invalid_run"
    if isinstance(error, (sqlite3.Error, OSError)):
        return "storage"
    if isinstance(error, (ValueError, TypeError, KeyError)):
        return "invalid_request"
    return "unavailable"
