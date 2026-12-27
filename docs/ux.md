# Desktop usability and accessibility checks

## Control inventory

Run `node --max-old-space-size=96 acceptance/ui_inventory.cjs --review` after installing dependencies. [The scanner](../acceptance/ui_inventory.cjs) reports static JSX sites in the renderer. Omit `--review` for the line-by-line list or use `--json` for structured findings. It never runs an application or invokes a button handler.

The audited source has 128 interactive native templates. These include 107 button handlers, 13 editable fields with bindings and 8 native disclosures. There are 68 overlapping local component call sites. The disabled recipient option and the conditional cancel action require review. A bound handler alone gives no evidence that an action succeeds. Test permission, busy, keyboard, disabled and repeated states separately in a running application.

中文核对。静态清单在 12 个源文件中识别出 128 处可操作控件，其中有 107 个按钮。另有 68 个组件调用，与前者重叠。失效收件人占位项与按任务状态出现的取消操作均已核对代码。仍需实际操作验证所有状态，包括键盘和异常路径。

For a first-time user study, use the [five-minute trial](first-use-trial.md). It provides a disposable task and an observation sheet. Automated timings below exclude human choice and installation.

## Reproduce the desktop path

Use a development checkout on an isolated Windows test account with the
[build prerequisites](build-pipeline.md). From the repository root run

```powershell
npm ci
npm run typecheck
npm run test:ui
npm run ui
npm run test:desktop
```

[Desktop acceptance](../acceptance/desktop.cjs) uses a new library and sample
projects. It substitutes native chooser selections and clipboard output. It
checks the first save, pause and resume, selective restore, cancellation,
backup, export, import and project separation. Read that run's report for
timing and pass status. The five-minute threshold measures automated time
from launch to first save, excluding installation and human decision time.

## Renderer checks on 2026-12-26

These observations came from an isolated Playwright browser with synthetic
IPC responses and blocked external requests. They are separate from desktop
acceptance. The fixture did not use personal folders, accounts or live agents.

| Repeat this interaction | Observed result |
| --- | --- |
| Start without installed agents. Choose a sample folder and start protection. | Two in-app actions plus the folder selection. File-only mode appeared without sign-in. Keyboard activation, pause and resume worked. |
| Tab through setup. Press Escape in setup, restore confirmation and project notes. | Tab wrapped inside the dialog. Escape returned focus to the invoking control. The second restore step focused its heading. |
| Compare 10,003 synthetic paths, filter to one and choose **Select matches only**. Change a preview hash in a separate attempt. | The renderer showed at most 80 rows per page, disclosed 10,002 hidden selections and requested one path after confirmation. A stale preview blocked submission. |
| Edit a summary, change language, cancel a handoff, then supply a denied handoff response. | The draft survived the language change. Cancellation sent no request. The denied action left a readable alert in the dialog. |
| Supply partial session data and an unverified review. Choose **Review again**. | Both recovery and event history warned about incomplete records. Retry targeted only the reviewer. |
| Mark Antigravity CLI as installed and launch-disabled. Enable it in the fixture. | Local summaries stayed available. Enabling exposed team and handoff choices. Native session and separate profile controls stayed hidden. |

Inspect each page at 930 × 608 and 620 × 404 CSS pixels with device scale
factor 1.5. The smaller viewport approximates 150% window zoom. No horizontal
page overflow was observed on the checked screens. Windows forced colors
were emulated for the file-only first-use path.

For an independent accessibility pass, install `axe-core@4.10.3` in a
separate test workspace. Inject it with Playwright before navigation using
`page.addInitScript({ path: require.resolve('axe-core/axe.min.js') })`.
After each screen becomes ready, evaluate

```js
const issues = await page.evaluate(async () => {
  const result = await window.axe.run({
    runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa', 'best-practice'] }
  })
  return result.violations.map(rule => [rule.id, rule.nodes.map(node => node.target)])
})
```

The sampled English screens covered welcome, setup, overview, timeline,
comparison, confirmation, recovery, notes, handoff, settings and team progress.
Chinese samples included all four pages, denied consent, task evidence and
experimental-provider states. The final scans reported no violations for the
selected rules. The temporary browser fixture is separate from the repository
tests. These checks do not certify WCAG compliance, screen-reader behavior,
native zoom shortcuts, real account access or human onboarding time.

## Packaged and development desktop results

Both Windows desktop checks used synthetic projects and the real local storage
engine. Neither run requested a provider launch or changed system startup.

| Run | Observed result |
| --- | --- |
| [Portable Windows application](acceptance-results/windows-portable-desktop.json) | All 13 checks passed under a non-elevated account. The app opened a fresh library in `UserData`, showed manual startup and kept tray controls available. It captured two edits automatically, quit cleanly, reopened the same records, preserved edits on cancellation, restored only the selected file and saved the displaced bytes. After the fixture project moved, a cancelled rescue left the destination unchanged and a confirmed rescue produced a new copy. Both exits were clean. Only the native folder choice was supplied by the test. |
| [Development Electron application](acceptance-results/windows-electron-desktop.json) | All 13 checks passed. The first save took 3.072 seconds with three primary actions including folder selection. The run covered pause and resume, selective restore, new-copy confirmation and replay rejection, local exports, separate project records, archive, tray and reopen. It substituted native chooser selections and clipboard output. |

The portable results apply to the executable digest in the linked record.
These runs do not establish installer behavior or human onboarding time.

### Optional packaged desktop soak

Two optional exercises each require a fresh portable extraction and matching SHA-256 values. Supply only one mode at a time. The harness redirects its profile and working directory and retains the strict package inventory checks.

- `--first-use` exercises the [Cafe scenario](first-use-trial.md) from the welcome page. It supplies a native folder picker response and a Markdown file path. After a real selective restore and clean relaunch, the driver verifies the four saved states and checks that the edited note did not become a default handoff. An [independent consistency checker](../acceptance/verify_first_use.py) binds the receipt to a trusted package report.
- `--multi-project` protects Garden and Harbor. The actual UI pauses and archives Garden while Harbor keeps saving. It cancels and then confirms a JSON export and an import and verifies the two timelines after restart. Native file selection uses only the new fixtures. Neither exercise requests an agent launch.

Use the [portable desktop runner](../acceptance/portable_desktop.cjs) from a
standard Windows account after independently checking the archive and manifest.
Supply `--root` with a **new** extraction on local NTFS drive D outside the
checkout, `--sha256` with the expected application executable digest,
`--tree-sha256` with the trusted `tree_digest` from the package verification
report and `--soak-seconds 5400` for a 90-minute run. The runner verifies
all application files, including the portable mode marker, before both
launches and after the second exit. The optional interval accepts
60–7,200 whole seconds. Keep the machine awake. The test retains its isolated
data and projects for inspection.

Once the two original files are saved, the test closes its own window to the tray, verifies that it remains open in the background, and changes a separate source
file every 30 seconds. It polls every 500 ms until the saved version contains
the new text, with a 25-second deadline. After bringing its test window back without activation it reopens the library,
selectively restores one file and rescues the original version to a new folder.

Every 15 seconds the runner samples `app.getAppMetrics()` and sums processes
by type. CPU uses Electron's reported percentages, excluding the initial
zero. Working sets are in KiB and may double-count shared pages. GPU process
memory measures host RAM. Python and the test runner are excluded. Disk
figures count logical bytes under `UserData`, with `Library` also reported as
a subset. Timings include polling and preview reads. Inspect the JSON result
for the measured duration, missed deadlines, sample counts and distributions.

## Repeatable renderer checks

After `npm run ui`, run `node acceptance/ui_states.cjs` with a local Playwright
Chromium installation or Google Chrome. The [renderer check](../acceptance/ui_states.cjs)
loads the built Vite files into a temporary browser profile with an offline
context. Only local build assets are served. Unexpected requests fail the check.
All app responses, file previews, profiles, settings and run statuses are synthetic.
The [Windows renderer report](acceptance-results/windows-renderer-states.json)
records 23 passing groups and zero unexpected requests.

| Area | Observed behavior |
| --- | --- |
| Portable storage | Settings and Recovery showed the history path and the private `UserData` notice. Sign-in startup was disabled. The tray switch stayed usable. |
| Low storage | A supplied English warning appeared near the top of Settings and Recovery without a project. Clearing it kept the path visible. A Chinese warning appeared on both pages with a project open. |
| Installed settings | The sign-in switch was available. A denied change left it off with a readable message. Retrying and switching it off again sent the requested preferences. |
| Profiles and agents | An unavailable configuration preserved the typed name. Removing a profile required confirmation. Losing a selected environment disabled launch and preserved the request without silently selecting another account. Disabled agents still allowed local export. |
| Role preview | With Codex and Antigravity selected, swapping development and testing twice restored the suggested roles. Codex remained the reviewer. Losing a participant disabled launch. Clearing the selection left no participants. |
| Collaboration drafts | Navigation to agent settings and back preserved the request and selected roles. Granting Antigravity permission did not add it to a pending team. Drafts stayed separate by project and were cleared on archive, window reload or successful launch. Failed launches preserved the input. |
| Lost permissions and unsaved state | A missing reassignment target blocked confirmation. A pending queue save disabled actions that could duplicate an operation. |
| Interrupted runs | Pause, stop and resume required confirmation. Escape returned focus without sending the action. A disabled participant and paused protection each prevented resume. Task controls addressed the selected task and eligible recipient. |
| Review and merge | Unverified tests and conflicting proposals blocked integration. The retry action targeted the reviewer alone. Cancelling an eligible merge sent no write request. |
| Run history | With 23 entries and the oldest run active, the first view selected that run. Newer and older pages were accessible. The active run remained reachable from the first page, and the control to create another run stayed hidden. |
| Original folder missing | A version with no saved files could not be copied. An older version preview listed the destination, file and directory counts, bytes, skipped items and undisplayed paths. Cancelling the folder picker, choosing Cancel or pressing Escape sent no save request. |
| Copy confirmation | A rejected preview required a fresh selection. A confirmed copy used only the selected project, version and new consent proof. The read-only result field allowed selection of the destination returned by the service. No folder was opened automatically. |

The checks exercise layouts at 930 × 608 and 620 × 404 CSS pixels with a
device scale factor of 1.5. The smaller viewport approximates enlarged UI.
They do not press native zoom shortcuts, exhaust a disk, change Windows startup,
execute jobs, recover real files or read actual account profiles. The
Antigravity notice follows the saved guard setting in this fixture. This UI
check does not probe a proxy or verify a provider login.
