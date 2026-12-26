# Windows distribution review

**Decision on 2026-12-26 · hold external binary distribution.** Agent Blackbox 0.1.0 x64 has a local notice inventory. There are still open questions about source availability, Microsoft redistribution terms and the generated installer. This engineering review gives maintainers evidence to collect before release. It grants no legal clearance.

**中文结论**　暂缓对外分发安装程序与免安装 ZIP。两者均需核实媒体库和浏览器组件对应源码、Python 内置依赖声明以及微软运行库分发条件。安装程序还需确认实际嵌入的插件及其授权。项目源码可以单独审核，公开范围、名称与许可证仍需项目所有者确认。

## What was inspected

The review covers the unpacked Windows application, its license texts and PE version metadata, installed package metadata, generated installer metadata, and license files and version metadata for the referenced packaging tools. No installer was executed or unpacked here. Recheck each final artifact against its own build record. The [build guide](build-pipeline.md) distinguishes staging checks, ZIP comparison and installed-file verification.

- **Both Windows editions** contain the Electron runtime, Python distribution and compiled renderer. Keep the application license and notice, the complete `resources/notices` directory, the Python license and both Electron license files. [Dependency inventory](dependencies.md) covers the bundled React, Scheduler, Lucide, Vite and Rolldown notices.
- **Setup only** adds a generated installer and uninstaller. Their embedded code needs its own inventory. The portable ZIP uses the unpacked app tree and bypasses NSIS.
- **Source checkout** contains package definitions and build scripts. Keep dependency caches, downloaded binaries, private profiles and generated build logs out of it. A source archive of this application alone cannot supply the corresponding sources of redistributed libraries. [Apache-2.0 §4](https://www.apache.org/licenses/LICENSE-2.0) covers copies of the project license, notices, attribution and marking modified files where applicable. Third parties retain separate terms.

## Electron and Chromium

The recorded [Electron 45.8.2 release](https://releases.electronjs.org/release/v45.8.2) maps to Chromium 156.0.8078.159, Node.js 24.24.0 and V8 15.6.75.113-electron.c7ba4130c1049e77. Node used on the build host is separate. The [Electron MIT license](https://github.com/electron/electron/blob/v45.8.2/LICENSE) is present in `LICENSE.electron.txt` and the notice folder. Preserve the copyright and permission text. Retain `LICENSES.chromium.html` intact for Chromium's BSD conditions, Node.js, V8, ICU and other component notices.

There are **503 credit headings** in the candidate HTML, including platform-specific entries. A heading alone does not establish that a library shipped in this Windows build. The following files or credit entries need review.

| Evidence in the candidate | Action before external distribution |
| --- | --- |
| `ffmpeg.dll` and the FFmpeg entry with LGPL text | Resolve the exact Chromium FFmpeg revision, patches, generated configuration, enabled codecs and linking mode. Confirm no incompatible GPL or nonfree build options. Record codec and patent review for intended markets. The DLL filename cannot settle these questions. [FFmpeg license and checklist](https://www.ffmpeg.org/legal.html) |
| WebKit credit with multiple historical license texts | Identify applicable files and license alternatives in the actual Blink build. Document the source and relinking route for any LGPL-covered parts, including statically linked code. A replaceable FFmpeg DLL addresses only the media-library question. [Electron dependencies and patch model](https://www.electronjs.org/docs/latest/development/source-code-directory-structure) |
| MPL entries including Mozilla Windows Cert code, Eigen and Symphonia | For each included MPL-covered file, identify version, local patches, license version and actual source location. Tell recipients how to obtain that source, retain notices and avoid restrictions on source rights. Check separate older or multi-license entries individually. [MPL 2.0 §§3.1–3.4](https://www.mozilla.org/en-GB/MPL/2.0/) |
| `d3dcompiler_47.dll` 10.0.28000.2270 and `dxcompiler.dll` 1.9.2609.0 | Confirm redistributable SDK provenance for the former and keep the application-local layout. The latter identifies a Google Dawn custom build. Match the LLVM and other compiler notices to that fork, including applicable exceptions. [Windows SDK deployment](https://learn.microsoft.com/en-us/windows/win32/directx-sdk--august-2009-) · [DirectX Shader Compiler license](https://github.com/microsoft/DirectXShaderCompiler/blob/main/LICENSE.TXT) |
| `vk_swiftshader.dll` 5.0.0 and Vulkan loader metadata 1.4.364.0 | Keep SwiftShader and Vulkan Loader Components credits. Check upstream Apache notices and the loader's per-file exceptions for the actual build. Retain the related ICD and runtime files as reviewed. |

**Required release evidence for LGPL 2.1 components.** Under [the license included by FFmpeg, §§4 and 6](https://github.com/FFmpeg/FFmpeg/blob/master/COPYING.LGPLv2.1), account for library distribution as well as the linked application. Record the chosen compliance route. A practical download release can offer the exact library source, changes and build scripts alongside the binaries. Provide a prominent usage notice, the license and accessible source instructions. Verify an interface-compatible modified library can be used, or supply the materials required for relinking. Preserve users' ability to modify for their own use and debug those modifications. Check other license versions separately. The release materials reviewed here do not establish a matching source bundle, working source links or replacement verification.

## Python embedded distribution

The [official CPython 3.13.15 x64 embedded ZIP](https://www.python.org/downloads/release/python-31315/) digest matches the archive pin in [runtime staging](../scripts/runtime.py). Keep `resources/runtime/LICENSE.txt` and its duplicate `resources/notices/python.txt`. They include the PSF terms, historical notices, Microsoft conditions, bzip2, libffi and Apache text. Keep the interpreter distribution intact and separately identify any future Python modifications with a summary as required by the [Python license](https://docs.python.org/3.13/license.html).

The [PSF SPDX inventory specific to this ZIP](https://www.python.org/ftp/python/3.13.15/python-3.13.15-embed-amd64.zip.spdx.json) has an empty file list and reports `NOASSERTION` for the companion libraries. It identifies versions and suppliers without settling per-file licensing.

| Candidate or SPDX evidence | Required follow-up |
| --- | --- |
| `python.exe`, `pythonw.exe`, `python3.dll`, `python313.dll` and extension modules at 3.13.15 | Retain PSF and predecessor terms. Compare all shipped files with the pinned archive. Assess supported patch levels separately before a new release. |
| `libcrypto-3.dll`, `libssl-3.dll` 3.0.21 | Preserve the [OpenSSL 3.0.21 Apache license](https://github.com/openssl/openssl/blob/openssl-3.0.21/LICENSE.txt). Map the otherwise unlabeled Apache text in the Python notice to the libraries. Check any upstream NOTICE content and third-party exceptions. |
| `sqlite3.dll` 3.50.4.0 and `libffi-8.dll` | [SQLite](https://www.sqlite.org/copyright.html) dedicates its original code to the public domain. Check additions separately. The PSF inventory identifies [libffi 3.4.4](https://github.com/libffi/libffi/blob/v3.4.4/LICENSE). Preserve its copyright and MIT permission text. |
| `vcruntime140.dll` and `vcruntime140_1.dll` 14.51.36247.0 | **Open**. Record the applicable Microsoft grant, redistributable list, publisher eligibility and downstream acceptance mechanism. The embedded Python notice also covers linked Microsoft code in executables and extensions. It calls for protective terms for downstream distributors and external users. Keep restrictions specific to Microsoft code, preserve notices and avoid implied endorsement. A copy of the notice alone does not establish agreement. [Microsoft deployment terms](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files?view=msvc-170) · [2026 redistribution list](https://learn.microsoft.com/en-us/visualstudio/releases/2026/redistribution) |
| `_bz2.pyd`, `pyexpat.pyd`, `_decimal.pyd`, `_lzma.pyd` and statically linked libraries | Reconcile bzip2 1.0.8, [Expat 2.8.2](https://github.com/libexpat/libexpat/blob/R_2_8_2/expat/COPYING), [mpdecimal](https://www.bytereef.org/mpdecimal/) 4.0.0 and 2.5.1, [XZ](https://tukaani.org/xz/) 5.2.5 and [zlib](https://www.zlib.net/zlib_license.html) 1.3.1 against the build. Expat and mpdecimal attribution is not separately identified in the embedded Python notice. Add the applicable original notices wherever missing. |
| Other PSF SPDX entries | Check [HACL* revision bb3d0dc8](https://github.com/hacl-star/hacl-star/blob/bb3d0dc8d9d15a5cd51094d5b69e70aa09005ff0/LICENSE), [libb2](https://github.com/BLAKE2/libb2/blob/master/COPYING) 0.98.1, macholib 1.0, Tcl and Tk 8.6.15.0 against the actual build. The inspected tree has no standalone Tcl or Tk DLL. Resolve applicability before assigning license obligations from metadata alone. |

## Installer and build-tool boundary

[Project packaging metadata](../package.json) selects a per-user, one-click NSIS installer with elevation and the packaged elevation helper disabled. The build uses electron-builder and app-builder-lib 26.18.0. Keep the [builder MIT notice](https://github.com/electron-userland/electron-builder/blob/master/LICENSE) for substantial template code copied into a distributed work. The builder's MIT grant covers neither every downloaded tool nor each plug-in.

| Evidence | Distribution question |
| --- | --- |
| [NSIS 3.0.4.1](https://github.com/electron-userland/electron-builder-binaries/releases/tag/nsis-3.0.4.1) and [resources 3.4.1](https://github.com/electron-userland/electron-builder-binaries/releases/tag/nsis-resources-3.4.1) | The local default toolset metadata and the referenced build cache agree. Generated metadata refers to the resources' Unicode plug-in directory and the StdUtils header. The cached NSIS `COPYING` and [NSIS Appendix I](https://nsis.sourceforge.io/Docs/AppendixI.html) identify zlib/libpng for the core, separate bzip2 conditions and CPL 1.0 for the LZMA module. Its special linking exception covers linked code. Review any modifications to the module and the actual compressor used. |
| Cached `StdUtils.dll` 1.1.4.0 and `nsis7z.dll` 19.00.0.0 | **Open**. [StdUtils](https://github.com/lordmulder/stdutils) uses LGPL 2.1 or later and clarifies the treatment of installers using verbatim plug-in copies through NSIS. Check the library's own notice and source duties. The [Nsis7z maintainer](https://nsis.sourceforge.io/Nsis7z_plug-in) describes an LGPL route. Match the actual binary to its exact plug-in and 7-Zip sources before relying on it. |
| Other cached Unicode plug-ins | EmbedHTML 1.0.0.3, INetC 1.0.5.6, nsisunz, nsProcess, SpiderBanner, UAC and WinShell are available to the compiler. No separate license files were identified in the resource bundle. Check inclusion in setup **and** uninstall, identify upstream licenses and furnish required notices and sources for any embedded copies. |
| [7zip tool bundle 1.0.0](https://github.com/electron-userland/electron-builder-binaries/releases/tag/7zip@1.0.0) | The cached `7za.exe` reports 24.09. Its `COPYING` and `LICENSE.txt` identify LGPL 2.1, file-specific BSD terms, public-domain files and an unRAR restriction. See the [7-Zip license overview](https://www.7-zip.org/license.txt). This build-host archiver is separate from the installer decompression plug-in. Do not publish the packaging cache. |
| [winCodeSign 2.6.0](https://github.com/electron-userland/electron-builder-binaries/releases/tag/winCodeSign-2.6.0) and [icons 1.2.3](https://github.com/electron-userland/electron-builder-binaries/releases/tag/icons@1.2.3) | These are possible tooling downloads listed in the local builder metadata. Actual downloads or inclusion in this build were not established. If used, record the selected tools and licenses, check Microsoft SDK scope and the rights to any artwork shipped. The project supplies its own icon inputs. [Toolset selection](https://www.electron.build/docs/api/app-builder-lib.interface.toolsetconfig/) |

## Evidence to preserve with the candidate

These SHA-256 values identify the reviewed **notice files**. Compare them again after rebuilding. They say nothing about which version of a library was compiled into an executable.

| Notice | SHA-256 |
| --- | --- |
| `LICENSE.electron.txt` | `5154e165bd6c2cc0cfbcd8916498c7abab0497923bafcd5cb07673fe8480087d` |
| `LICENSES.chromium.html` | `438eec3367c72097014af514ec0b7ddb3c8cc0830f7f699ab396931ed96ee888` |
| `resources/runtime/LICENSE.txt` | `62bec384df47b0328307db41455ff6ea2559e5546b394ac69148561b21703120` |
| Cached NSIS `COPYING` | `3c8de989f6504d52f5f8dfafedb6668cd47201f5d01f1319570727c091425dd6` |

Before any external binary release, maintainers should attach the following to the release review.

1. Record artifact hashes, the signed-off source revision, exact third-party source locations and a component-to-notice map. Test recipient access to required source materials.
2. Confirm the Microsoft redistribution basis and any downstream terms for both delivery methods. Keep those terms separate from the project's open-source license.
3. For Setup, obtain compiler output identifying the actual embedded plug-ins and compression modules. Match their licenses and corresponding sources to both installer and uninstaller. Keep private build-machine paths out of public records.
4. Compare an installed copy and the portable archive with the reviewed manifest. Verify notice accessibility, DLL substitution or relinking where required, and any newly added third-party texts. Update the packaging checks together with the files they verify.
5. Record unresolved items and obtain the owner's explicit approval for the name, license and disclosure scope. Keep public CI artifacts disabled or private until the same checks apply to them.
