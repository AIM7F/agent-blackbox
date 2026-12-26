# Desktop usability and accessibility checks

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

## Portable storage checks to run

The following criteria were added after these scans. They have not yet been
verified in a running build. Use synthetic state in an isolated renderer.
Do not fill a disk to trigger an alert.

1. Supply `portable: true` with a sample history path and no storage warning.
   Settings and Recovery should show the history location and explain that
   private `UserData` must be kept intact through upgrades and excluded from
   shared copies. The sign-in switch should be off and disabled. The tray
   control should remain available.
2. Supply a localized `storage_warning` string. Confirm the notice appears
   near the top of both pages, including Recovery with no project selected.
   Clearing the warning must preserve the history location.
3. With `portable: false`, confirm the ordinary sign-in switch is available
   and the portable-only advice is absent. Do not change system startup for
   this check.
