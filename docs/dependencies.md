# Dependency and notice audit

**Scope** — Windows x64, Agent Blackbox 0.1.0, 2026-12-26. This is a local evidence inventory. A successful check confirms the listed metadata and notice files. Distribution clearance still needs the human reviews below.

**中文摘要** — 本次核对覆盖 npm 锁文件、Windows 运行时及随附的许可文本。工程源码拟采用 Apache-2.0，第三方组件保留各自许可。检查通过只说明所列文件和元数据一致。公开分发前仍需核对 Electron 与 FFmpeg 对应源码、微软运行库、安装器及附带组件的分发条件，并取得项目所有者对名称、许可证和公开范围的确认。

## Reproduce offline

Use Python 3.13 in the source checkout. [The checker](../scripts/check_licenses.py) reads local files only. It downloads nothing, runs no JavaScript, starts no agent and writes no report to disk.

```powershell
python -B scripts/check_licenses.py
python -B -m unittest tests.test_licenses
python -B scripts/check_licenses.py --staged
python -B scripts/check_licenses.py --packaged
python -B scripts/check_licenses.py --packaged --json
```

- **Source** checks the root license, npm lock records, expected renderer and desktop packages, static imports and the CPython archive pin. This mode can run before installing npm dependencies.
- **Unit tests** check every lock path and reject changed notice text, missing or unexpected notices, version mismatches and unreviewed imports in temporary fixtures.
- **Staged** also needs the installed npm packages and prepared `out/runtime` and `out/notices` folders. It checks upstream notice hashes, exact copies and the component manifest.
- **Packaged** also checks `release/win-unpacked` against the same evidence, including the Electron and Chromium notices. The separate [package checker](../acceptance/check_package.py) checks the archive, runtime and distribution payload. The license checker alone cannot prove the contents of an installed copy.
- **JSON** prints the full inventory by lock path, version, expression, role and optional status. Staged and packaged modes include notice digests. Exit code 1 indicates incomplete or mismatched evidence. Read the manual review list even after exit code 0.

## What goes into the Windows build

The application sources use the proposed [Apache-2.0 text](../LICENSE) and [project notice](../NOTICE). The package preserves them in the app archive and under `resources/notices`. Third-party texts retain their original notices and terms.

| Component | Version | Local evidence | Installed notice |
| --- | --- | --- | --- |
| React and React DOM | 19.3.1 | MIT, each npm package's LICENSE | `react.txt`, `react-dom.txt` |
| React Scheduler | 0.28.0 | MIT, React DOM dependency | `scheduler.txt` |
| Lucide React | 1.96.0 | ISC plus MIT text and attribution for the listed Feather-derived icons | `lucide-react.txt` |
| Electron | 45.8.2 | MIT shell plus separate Chromium third-party credits | `electron.txt`, installation root `LICENSE.electron.txt` and `LICENSES.chromium.html` |
| Vite | 8.4.6 | MIT and bundled dependency notices. The renderer includes its module-preload helper. | `vite.txt` |
| Rolldown | 1.6.0 | MIT and third-party notices retained for generated wrappers | `rolldown.txt`, `rolldown-third-party.txt` |
| CPython embedded x64 | 3.13.15 | Upstream license bundle, including PSF and companion texts | `python.txt` and `resources/runtime/LICENSE.txt` |

Short filenames in the table are relative to `resources/notices`. That folder also holds `Agent-Blackbox.txt`, `NOTICE.txt` and `components.json`, for a total of 12 files. [Runtime staging](../scripts/runtime.py) copies upstream notices verbatim. The audit independently pins expected notice bytes. For example, the three React packages share the same license text, so each file is still checked.

The Python service uses the standard library. The desktop app can invoke separately installed Codex, Claude Code, Gemini CLI or Google Antigravity CLI through authorized local environments. No vendor CLI or user profile belongs in the Windows package.

## npm lock inventory

[package-lock.json](../package-lock.json) contains 334 non-root package paths, 319 distinct name/version pairs and 52 optional entries. Every path carries a license expression and a SHA-512 integrity field. npm marks all entries as development dependencies. The renderer bundles four packages into its output. Electron supplies the desktop runtime. Two bundlers can contribute helper code. The other 327 paths are classified as build or test dependencies under the current packaging rules.

| Declared expression | All paths | Build or test only |
| --- | ---: | ---: |
| MIT | 245 | 239 |
| ISC | 36 | 35 |
| MPL-2.0 | 12 | 12 |
| Apache-2.0 | 11 | 11 |
| BSD-3-Clause | 10 | 10 |
| BlueOak-1.0.0 | 9 | 9 |
| BSD-2-Clause | 5 | 5 |
| 0BSD, Python-2.0, WTFPL, WTFPL OR ISC, (MIT OR CC0-1.0), (WTFPL OR MIT) | 1 each | 1 each |

The MPL-2.0 entries are Lightning CSS 1.33.0 and its platform packages. Other build-only cases include argparse under Python-2.0, truncate-utf8-bytes under WTFPL, sanitize-filename under WTFPL OR ISC and utf8-byte-length under (WTFPL OR MIT). Revisit these classifications if distributing a development environment, vendoring tools, adding imports or changing the build pipeline. The application ships compiled assets, without a general copy of `node_modules`.

## Outstanding release review

See the [Windows distribution review and release checklist](distribution-review.md) · [Windows 分发审核和发布前核对表](distribution-review.md).

1. **Electron and Chromium.** The local HTML credits include FFmpeg, Node.js, V8, SQLite, SwiftShader and DirectX entries. Some FFmpeg terms depend on the compiled features. Identify the exact upstream build and corresponding source, then review required attribution, source availability and replacement conditions before redistribution. A license index cannot establish which optional features were enabled.
2. **CPython and native libraries.** Review Microsoft Distributable Code terms in the upstream Python notice. Check the embedded DLLs, including Visual C++ runtime components, SQLite and the cryptography libraries, against the actual redistributable package. Hash agreement establishes file identity only.
3. **Installer.** Review NSIS, its plug-ins and downloaded packaging components separately. The npm license of electron-builder does not cover every generated installer component. Keep a record of versions and upstream evidence for the exact release candidate.
4. **Changes and approvals.** Static import scanning cannot resolve every dynamic import or bundled asset. Inspect generated output on upgrades, review changed texts and update the independent pins only after review. Confirm the project name, license and publication scope with the owner before making any release public.
