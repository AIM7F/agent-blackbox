"""Inspect an unsigned Windows build without installing it or launching Electron."""
from __future__ import annotations

import argparse
import ctypes
from hashlib import file_digest, sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

if __package__:
    from .check_release import SIGNATURES
else:
    # Isolated script launches omit the directory of the script from sys.path.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check_release import SIGNATURES


ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "release"
UNPACKED = RELEASE / "win-unpacked"
RESOURCES = UNPACKED / "resources"
MODULES = ROOT / "node_modules"
PYTHON = "3.13.15"
ARCHIVE = f"python-{PYTHON}-embed-amd64.zip"
PIN = "d1f04d990aee1253d8569e8e5104e30fa9f5fa830899f14843448872d936a2cf"
MIB = 1 << 20
NAME = "Agent Blackbox"
NOTICES = ("react", "react-dom", "scheduler", "lucide-react", "electron", "vite", "rolldown")
APP_PREFIX = "Agent Blackbox/App/"
MARKER = APP_PREFIX + "resources/portable.mode"
README = "Agent Blackbox/Readme.txt"
MARKER_BYTES = b"Agent Blackbox Portable 1\n"
README_BYTES = """Agent Blackbox · Windows x64

1. 请把整个压缩包解压到本机 NTFS 磁盘上私有、可写的新文件夹，避开共享盘、同步盘和工程目录。
2. 打开 App 文件夹，双击 Agent Blackbox.exe。选择工程后，点击“开始保护”。
3. UserData 将在 App 旁边创建，单独保存本机记录。请使用原 Windows 账号打开。便携版没有登录启动项。
4. 升级或移动前完全退出应用，另行备份 UserData。请勿上传或分享含个人记录的文件夹。
5. 记录库和工程所在磁盘需保留 512 MiB 以上可用空间，另留出保存和恢复所需空间。
   Windows 和编程代理仍可能在系统盘写入数据。
6. 换电脑时，请在新机全新解压原始 ZIP，单独复制工程文件并导入已核对的交接摘要。
   保留旧机 UserData。不要搬用旧账号的登录凭据或更改所有者权限。

1. Extract the entire ZIP to a new private, writable local NTFS folder outside projects and synced or shared folders.
2. Open App and double-click Agent Blackbox.exe. Choose a project and click Start protection.
3. UserData beside App stores separate history. Use the original Windows account. Portable startup is manual.
4. Quit fully and back up UserData before moving or upgrading. Keep this folder private.
5. Keep over 512 MiB free on both the library and project drives, plus room for saves and restores.
   Windows and coding agents may still write to the system drive.
6. On another PC extract a fresh ZIP. Copy project files separately and import a reviewed handoff.
   Keep the original UserData. Never copy login credentials or change folder ownership.
""".replace("\n", "\r\n").encode("utf-8")


class Invalid(Exception):
    """Only controlled messages reach stdout. Unknown file names and bytes stay private."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def regular(path, *, directory=False):
    info = path.lstat()
    require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "unexpected reparse point")
    if directory:
        require(stat.S_ISDIR(info.st_mode), "non-directory at required location")
    else:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "linked or non-regular file")
    return info.st_size


def inventory():
    """Allow only a small, local, ordinary tree. Don't follow links while enumerating."""
    regular(RELEASE, directory=True)
    files, folders = {}, set()
    pending = [UNPACKED]
    while pending:
        folder = pending.pop()
        regular(folder, directory=True)
        for child in folder.iterdir():
            relative = child.relative_to(UNPACKED).as_posix()
            if stat.S_ISDIR(child.lstat().st_mode):
                folders.add(relative)
                pending.append(child)
            else:
                files[relative] = regular(child)
            require(len(files) + len(folders) <= 512, "unexpected file or directory count")
    require(0 < sum(files.values()) <= 550 * MIB, "unpacked size outside budget")
    require(folders == {"locales", "resources", "resources/notices", "resources/runtime",
                        "resources/runtime/blackbox", "resources/runtime/blackbox/adapters"},
            "missing or unexpected package directory")
    return files


def unique(items):
    result = dict(items)
    require(len(items) == len(result), "duplicate key in packaged metadata")
    return result


def read_json(raw):
    return json.loads(raw, object_pairs_hook=unique)


PLATFORM_TOOLS = {"scripts/posix_bundle.py", "acceptance/native_smoke.py"}
REQUIRED = PLATFORM_TOOLS | {"LICENSE", "NOTICE", "assets/icon.png", "desktop/main.cjs", "desktop/bridge.cjs",
            "desktop/preload.cjs", "desktop/display.cjs", "package.json", "package-lock.json",
            "blackbox/__main__.py", "blackbox/__init__.py"}


def archived_source():
    """Check the trusted source ZIP's manifest. Never fall back for a Git working tree."""
    manifest = ROOT / "SOURCE-MANIFEST.json"
    require(not os.path.lexists(ROOT / ".git") and manifest.is_file(),
            "use a Git checkout or a source ZIP containing SOURCE-MANIFEST.json")
    require(0 < regular(manifest) < MIB, "invalid source manifest size")
    meta = read_json(manifest.read_bytes())
    require(isinstance(meta, dict) and meta.get("format") == "agent-blackbox.source.v1"
            and isinstance(meta.get("commit"), str)
            and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", meta["commit"])
            and isinstance(meta.get("files"), dict), "invalid source manifest")
    expected = meta["files"]
    require(REQUIRED <= expected.keys() and len(expected) <= 4096
            and len(expected) == len(set(n.casefold() for n in expected)),
            "missing or ambiguous sources in source manifest")
    budget = 96 * MIB
    files = {}
    for name, checksum in expected.items():
        parts = name.split("/")
        require(all(re.fullmatch(r"[\w.-]+", p) and not p.endswith(".")
                    and not (os.name == "nt" and os.path.isreserved(p))
                    for p in parts) and parts[0].lower() not in (".git", "node_modules", "release", "out")
                and isinstance(checksum, str) and re.fullmatch(r"[a-f0-9]{64}", checksum),
                "invalid source path or digest in manifest")
        path = ROOT
        for part in parts[:-1]:
            path = path / part
            regular(path, directory=True)
        path = path / parts[-1]
        size = regular(path)
        require(size <= min(16 * MIB, budget), "source file size outside budget")
        budget -= size
        data = path.read_bytes()
        require(len(data) == size and sha256(data).hexdigest() == checksum, "source ZIP content changed")
        files[name] = data
    return files


def indexed_source():
    """Use the actual Git blobs, not a potentially modified checkout or untracked .py."""
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}

    def git(*args, data=None):
        return subprocess.run(["git", "--no-replace-objects", *args], cwd=ROOT, env=env,
                              input=data, capture_output=True, check=True, timeout=20).stdout

    files = {}
    entries = git("ls-files", "--stage", "-z", "--", "blackbox", "desktop", "LICENSE", "NOTICE",
                  "assets/icon.png", "package.json", "package-lock.json", *sorted(PLATFORM_TOOLS))
    for row in entries.rstrip(b"\0").split(b"\0"):
        meta, path = row.split(b"\t", 1)
        mode, key, stage = meta.split()
        require(mode in (b"100644", b"100755") and stage == b"0", "unmerged or linked Git source")
        files[path.decode()] = key
    require(REQUIRED <= files.keys(), "required sources or licenses missing from the Git index")
    blobs = BytesIO(git("cat-file", "--batch", data=b"".join(oid + b"\n" for oid in files.values())))
    for name, key in files.items():
        oid, kind, length = blobs.readline().split()
        require(oid == key and kind == b"blob" and int(length) <= 16 * MIB, "invalid Git source")
        files[name] = blobs.read(int(length))
        require(blobs.read(1) == b"\n", "truncated Git blob")
    return files


def asar_entries(path):
    """Read the Chromium Pickle header and verify every ASAR payload in memory."""
    require(16 < path.stat().st_size <= 16 * MIB, "invalid ASAR size")
    return asar_bytes(path.read_bytes())


def asar_bytes(data):
    """Also used to check an embedded ASAR without extracting or executing it."""
    require(16 < len(data) <= 16 * MIB, "invalid ASAR size")
    marker, size, payload, length = struct.unpack_from("<4I", data)
    start = size + 8
    require(marker == 4 and size == payload + 4 and 0 <= payload - length - 4 <= 3
            and length < MIB and start <= len(data) and not any(data[16 + length:start]),
            "invalid ASAR header")
    items, spans = {}, set()

    def walk(node, prefix=""):
        require(set(node) == {"files"} and node["files"] and prefix.count("/") <= 3,
                "unsupported ASAR directory")
        for key, item in node["files"].items():
            require(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", key), "unsafe ASAR path")
            name = prefix + key
            if "files" in item:
                walk(item, name + "/")
                continue
            require(set(item) == {"integrity", "offset", "size"}, "link or unsupported ASAR member")
            offset = start + int(item["offset"])
            end = offset + item["size"]
            require(start <= offset < end <= len(data) and (offset, end) not in spans,
                    "ASAR member outside archive or duplicate extent")
            spans.add((offset, end))
            raw = data[offset:end]
            info = item["integrity"]
            block = info["blockSize"]
            require(type(block) is int and 1024 <= block <= 16 * MIB, "invalid ASAR block size")
            require(info == {"algorithm": "SHA256", "hash": sha256(raw).hexdigest(), "blockSize": block,
                             "blocks": [sha256(raw[i:i + block]).hexdigest()
                                        for i in range(0, len(raw), block)]}, "ASAR integrity mismatch")
            items[name] = raw

    walk(read_json(data[16:16 + length]))
    for offset, end in sorted(spans):
        require(offset == start, "unused bytes or overlapping ASAR members")
        start = end
    require(start == len(data), "unexpected data after ASAR members")
    return items


def matches(actual, wanted, label):
    require(actual == wanted, f"{label} inventory mismatch "
            f"({len(wanted - actual)} missing, {len(actual - wanted)} unexpected)")


def text_matches(first, second):
    return first.replace(b"\r\n", b"\n") == second.replace(b"\r\n", b"\n")


def check_app(source, package):
    app = asar_entries(RESOURCES / "app.asar")
    expected = {"package.json", "LICENSE", "NOTICE"}
    expected.update(n for n in source if re.fullmatch(r"desktop/[\w-]+\.cjs", n))
    ui = {"out/ui/index.html"}
    for item in (ROOT / "out/ui/assets").iterdir():
        require(re.fullmatch(r"[\w-]+\.(js|css)", item.name), "unexpected renderer build output")
        ui.add(item.relative_to(ROOT).as_posix())
    require(any(n.endswith(".js") for n in ui), "renderer JavaScript missing")
    matches(app.keys(), expected | ui, "ASAR")
    public = {k: v for k, v in package.items() if k not in ("scripts", "build", "devDependencies")}
    require(read_json(app["package.json"]) == public and public["main"] == "desktop/main.cjs"
            and public["productName"] == NAME, "embedded package metadata mismatch")
    for name in expected - {"package.json"}:
        require(text_matches(app[name], source[name]), f"ASAR source mismatch in {name}")
    for name in ui:
        require(app[name] == (ROOT / name).read_bytes(), "stale renderer asset")
        require(not any(pattern.search(app[name]) for pattern in SIGNATURES.values()),
                "potential private material in renderer")
    return len(app)


def check_runtime(archive, source, files):
    require(archive.is_file(), f"pass the original {ARCHIVE} using --runtime-archive")
    require(regular(archive) == 11009825, "unexpected Python archive size")
    data = archive.read_bytes()
    require(sha256(data).hexdigest() == PIN, "embedded Python reference archive failed verification")
    runtime = RESOURCES / "runtime"
    with ZipFile(BytesIO(data)) as ref:
        expected = set(ref.namelist())
        for name in expected:
            require((runtime / name).read_bytes() == ref.read(name), f"untrusted runtime file {name}")
    active = [s.strip() for s in (runtime / "python313._pth").read_text().splitlines()
              if s.strip() and not s.lstrip().startswith("#")]
    require(active == ["python313.zip", "."], "unisolated embedded interpreter")
    scripts = {n for n in source if re.fullmatch(r"blackbox/(?:adapters/)?[\w-]+\.py", n)}
    require(not any(re.match(r"(?:test_|conftest\.)", Path(n).name) for n in scripts),
            "test code in production package")
    names = {n.removeprefix("resources/runtime/") for n in files if n.startswith("resources/runtime/")}
    matches(names, expected | scripts, "runtime")
    stale = sorted(n for n in scripts if not text_matches((runtime / n).read_bytes(), source[n]))
    require(not stale, "packaged source differs from reviewed inputs in " + ", ".join(stale))
    return len(scripts)


def check_resources(source, lock, files):
    expected = {"resources/app.asar", "resources/icon.png", "resources/notices/components.json"}
    require("resources/elevate.exe" not in files, "unexpected NSIS elevation helper")
    require((RESOURCES / "icon.png").read_bytes() == source["assets/icon.png"], "icon mismatch")
    notices = {n: (MODULES / n / ("LICENSE.md" if n == "vite" else "LICENSE")).read_bytes()
               for n in NOTICES}
    notices["rolldown-third-party"] = (MODULES / "rolldown/THIRD-PARTY-LICENSE").read_bytes()
    notices.update({"python": (RESOURCES / "runtime/LICENSE.txt").read_bytes(),
                    "Agent-Blackbox": source["LICENSE"], "NOTICE": source["NOTICE"]})
    for name, content in notices.items():
        path = f"resources/notices/{name}.txt"
        expected.add(path)
        require(content and text_matches((UNPACKED / path).read_bytes(), content), f"notice mismatch {name}")
    versions = {n: lock["packages"]["node_modules/" + n]["version"] for n in NOTICES}
    versions["python"] = PYTHON
    require(read_json((RESOURCES / "notices/components.json").read_bytes()) == versions,
            "component version mismatch")
    dist = MODULES / "electron/dist"
    require((dist / "version").read_text().strip() == versions["electron"], "Electron version mismatch")
    for path in [*dist.glob("*"), *dist.glob("locales/*.pak")]:
        if path.name in {"version", "electron.exe", "resources", "locales"}:
            continue
        name = "LICENSE.electron.txt" if path.name == "LICENSE" else path.relative_to(dist).as_posix()
        require(re.fullmatch(r"locales/[\w-]+\.pak|[\w-]+\.(?:dll|pak|bin|dat|json)|"
                             r"LICENSES\.chromium\.html|LICENSE\.electron\.txt", name),
                "unexpected Electron distribution file")
        expected.add(name)
        require(digest(UNPACKED / name) == digest(path), "Electron dependency or notice mismatch")
    expected.add(NAME + ".exe")
    matches({n for n in files if not n.startswith("resources/runtime/")}, expected, "desktop")


def check_version(path, version):
    """Read PE version resources, never loading or executing the installer."""
    api = ctypes.WinDLL("version.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    size = api.GetFileVersionInfoSizeW(str(path), None)
    require(0 < size < MIB, "missing PE version resource")
    buf = ctypes.create_string_buffer(size)
    require(api.GetFileVersionInfoW(str(path), 0, len(buf), buf), "unreadable PE version")
    data, length = ctypes.c_void_p(), ctypes.c_uint()

    def query(key):
        require(api.VerQueryValueW(buf, key, ctypes.byref(data), ctypes.byref(length))
                and data.value and length.value, "missing PE version field")
        return data.value

    tags = query(r"\VarFileInfo\Translation")
    require(length.value >= 4, "malformed PE translation")
    language, encoding = struct.unpack("<HH", ctypes.string_at(tags, 4))
    for key, expected in (("ProductName", NAME), ("FileVersion", version)):
        ptr = query(f"\\StringFileInfo\\{language:04x}{encoding:04x}\\{key}")
        require(length.value < 256 and ctypes.wstring_at(ptr, length.value - 1) == expected,
                f"PE {key} mismatch")


def code_hash(path):
    """The packager rebrands PE resources but must preserve Electron's x64 code."""
    with path.open("rb") as binary:
        binary.seek(60)
        binary.seek(struct.unpack("<I", binary.read(4))[0])
        magic, arch, count, _, _, _, skip, _ = struct.unpack("<4sHHIIIHH", binary.read(24))
        require(magic == b"PE\0\0" and arch == 0x8664 and 0 < count < 64, "expected x64 PE")
        binary.seek(skip, 1)
        for _ in range(count):
            name, _, _, size, offset = struct.unpack_from("<8sIIII", binary.read(40))
            if name.rstrip(b"\0") == b".text":
                require(0 < size <= 300 * MIB and offset + size <= path.stat().st_size,
                        "invalid PE code bounds")
                binary.seek(offset)
                checksum = sha256()
                for left in range(size, 0, -MIB):
                    checksum.update(binary.read(min(MIB, left)))
                return checksum.digest()
    raise Invalid("missing executable code")


def smoke(version):
    """Only after static checks, run the private RPC service with an empty local profile."""
    with tempfile.TemporaryDirectory(prefix="blackbox-package-") as temp:
        base = Path(temp)
        home, library = base / "empty", base / "library"
        home.mkdir()
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
        env.update({k: str(home) for k in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "PATH")})
        env.update({"TEMP": temp, "TMP": temp})
        requests = b'{"id":1,"method":"state"}\n{"id":2,"method":"shutdown"}\n'
        child = subprocess.run([str(RESOURCES / "runtime/python.exe"), "-I", "-B", "-m",
                                "blackbox", "--data", str(library)], input=requests,
                               env=env, cwd=base, timeout=30, capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        require(child.returncode == 0 and not child.stderr, "isolated service failed to exit cleanly")
        first, last = [read_json(line) for line in child.stdout.splitlines()]
        state = first["result"]
        require(first["id"] == 1 and state["version"] == version and state["projects"] == []
                and not state["interrupted"] and Path(state["data_dir"]) == library
                and not any(a["available"] for a in state["agents"]), "unclean or unexpected initial state")
        require(last == {"id": 2, "result": True}, "shutdown was not acknowledged")
        uri = (library / "library.sqlite").as_uri() + "?mode=ro&immutable=1"
        db = sqlite3.connect(uri, uri=True)
        try:
            require(db.execute("PRAGMA quick_check").fetchone() == ("ok",) and
                    db.execute("SELECT value FROM meta WHERE name='open'").fetchone() == ("false",),
                    "temporary library integrity or shutdown marker failed")
        finally:
            db.close()


def review(archive, report):
    """Validate the installed file set before any bundling or service launch."""
    require(os.name == "nt", "the target requires a Windows host")
    files = inventory()
    report.update(files=len(files), unpacked_bytes=sum(files.values()))
    if os.path.lexists(ROOT / ".git"):
        source = indexed_source()
        report["source"] = "git-index"
    else:
        source = archived_source()
        report["source"] = "source-manifest"
    package = read_json(source["package.json"])
    lock = read_json(source["package-lock.json"])
    version = package["version"]
    require(re.fullmatch(r"\d+\.\d+\.\d+(?:-[\w.-]+)?", version)
            and version == lock["version"] == lock["packages"][""]["version"], "source version mismatch")
    report["version"] = version
    nsis = package["build"]["nsis"]
    require(all(nsis.get(k) is False for k in ("allowElevation", "packElevateHelper",
                                              "perMachine", "deleteAppDataOnUninstall")),
            "unexpected installer privileges or data removal policy")
    setup = RELEASE / f"Agent-Blackbox-{version}-x64-Setup.exe"
    report["installer_bytes"] = regular(setup)
    require(60 * MIB <= report["installer_bytes"] <= 200 * MIB, "installer size outside budget")
    report["installer_sha256"] = digest(setup)
    desktop = UNPACKED / (NAME + ".exe")
    report["desktop_sha256"] = digest(desktop)
    for binary in (desktop, setup):
        check_version(binary, version)
    reference_binary = MODULES / "electron/dist/electron.exe"
    require(reference_binary.is_file(), "run npm run build to prepare the locked Electron reference binary")
    require(code_hash(desktop) == code_hash(reference_binary),
            "desktop executable code differs from Electron")
    issues = []
    for key, test, args in (
        ("asar_members", check_app, (source, package)),
        ("python_sources", check_runtime, (archive, source, files)),
        ("", check_resources, (source, lock, files)),
    ):
        try:
            count = test(*args)
            if key:
                report[key] = count
        except Invalid as exc:
            issues.append(str(exc))
    require(not issues, " | ".join(issues))
    require(files == inventory(), "package changed during review")
    return files


def portable_path(version):
    return RELEASE / f"Agent-Blackbox-{version}-x64-Portable.zip"


def check_portable(path, files, report):
    """Compare every member without extracting files or launching the packaged app."""
    size = regular(path)
    require(0 < size <= 550 * MIB, "portable archive outside size budget")
    extras = {MARKER: MARKER_BYTES, README: README_BYTES}
    expected = {APP_PREFIX + name for name in files} | extras.keys()
    app = {MARKER.removeprefix(APP_PREFIX): sha256(MARKER_BYTES).hexdigest()}
    with ZipFile(path) as archive:
        require(not archive.comment and len(archive.infolist()) == len(expected),
                "unexpected portable archive metadata or member count")
        matches(set(archive.namelist()), expected, "portable ZIP")
        for member in archive.infolist():
            name = member.filename
            require(member.orig_filename == name and member.compress_type == ZIP_DEFLATED
                    and member.create_system == 0 and member.external_attr == 0x20
                    and not (member.flag_bits & 1 or member.extra or member.comment),
                    "unexpected ZIP member metadata")
            if name in extras:
                require(member.file_size == len(extras[name]) and archive.read(member) == extras[name],
                        "portable marker or readme mismatch")
                continue
            relative = name.removeprefix(APP_PREFIX)
            original = UNPACKED / relative
            require(member.file_size == files[relative] == regular(original),
                    "portable member size mismatch")
            with archive.open(member) as stream:
                app[relative] = file_digest(stream, "sha256").hexdigest()
                require(app[relative] == digest(original),
                        "portable payload differs from unpacked tree")
    require(inventory() == files, "package changed during ZIP verification")
    require(app[NAME + ".exe"] == report["desktop_sha256"], "application changed during review")
    # live_desktop.cjs walks each directory in JS string sort order. Bind the
    # reviewed archive to the same inventory, including the portable marker.
    rows = sorted(app.items(), key=lambda pair: tuple(part.encode("utf-16-be") for part in pair[0].split("/")))
    report["tree_digest"] = sha256(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    report.update(portable_bytes=size, portable_members=len(expected), portable_sha256=digest(path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-archive", type=Path,
                        help="local, pinned Python ZIP downloaded during npm run build")
    parser.add_argument("--portable", action="store_true", help="also check the matching standalone ZIP")
    parser.add_argument("--static-only", action="store_true", help="do not start the service")
    args = parser.parse_args()
    report = {"result": "FAIL", "service_smoke": "not run"}
    try:
        files = review(args.runtime_archive or Path(tempfile.gettempdir()) / ARCHIVE, report)
        if args.portable:
            check_portable(portable_path(report["version"]), files, report)
        if not args.static_only:
            report["service_smoke"] = "started"
            smoke(report["version"])
            require(files == inventory(), "service changed package inventory")
            report["service_smoke"] = "passed"
        report["result"] = "PASS"
    except Invalid as exc:
        report["error"] = str(exc)
    except Exception as exc:
        report["error"] = f"Incomplete package verification ({type(exc).__name__})"
    print(json.dumps(report, indent=2))
    return int(report["result"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
