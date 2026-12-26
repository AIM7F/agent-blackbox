"""Only known, actionable text crosses the service boundary. No raw provider exceptions."""
from __future__ import annotations

import errno
import sqlite3


MESSAGES = {
    "snapshot_alias": ("有文件名只相差大小写或在这里指向同一项。请先统一名称，或将版本另存为新副本。",
                       "Some names refer to the same file on this drive. Resolve the names or save the version as a new copy."),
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
    "pending_recovery": ("上一次写入中断，且文件又有变化。请先核对时间线里的安全备份。", "A write was interrupted and files changed again. Review the safety backup on the timeline."),
    "invalid_profile": ("请选择这个代理已登记的独立环境。", "Choose a registered environment for this agent."),
    "profile_changed": ("当前账号目录与登记时不同。请切回原环境，或单独添加新环境。", "The account directory changed. Use the original environment or add the new one separately."),
    "profile_used": ("这个环境仍与工程或任务关联。请先保留它，以免丢失恢复路径。", "A project or task still uses this environment. Keep it available for recovery."),
    "profile_duplicate": ("该目录或名称已登记，请使用现有环境。", "This folder or name is already registered. Use the existing environment."),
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
    "unsafe_text": ("内容可能含有密钥或密码。请移除敏感信息后再试。", "Remove possible credentials from this text and try again."),
    "empty_text": ("请先填写内容。", "Enter some text first."),
    "too_large": ("内容过长，请缩短后再试。", "Shorten the text and try again."),
    "nothing_selected": ("请先选择要处理的文件。", "Select at least one file."),
    "confirmation": ("请先核对影响范围并确认这项操作。", "Review the affected items and confirm first."),
    "stale": ("文件已发生变化。请刷新差异，再次核对后重试。", "Files changed. Refresh the comparison, review the changes and try again."),
    "active_run": ("请先暂停或停止正在执行的协作任务。", "Pause or stop the active collaboration first."),
    "invalid_packet": ("无法读取这份交接文件。请选择有效的 Agent Blackbox 交接包。", "Choose a valid Agent Blackbox handoff file."),
    "invalid_run": ("任务状态已变化，或仍需独立审查。请刷新任务进度。", "The task changed or still needs review. Refresh its progress."),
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
