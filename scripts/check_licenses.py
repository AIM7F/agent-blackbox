"""Read-only, offline dependency and notice audit. Does not import the build scripts."""
from __future__ import annotations

import argparse
import ast
import base64
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
PYTHON = "3.13.15"
PYTHON_ARCHIVE = "d1f04d990aee1253d8569e8e5104e30fa9f5fa830899f14843448872d936a2cf"
PYTHON_NOTICE = "62bec384df47b0328307db41455ff6ea2559e5546b394ac69148561b21703120"
CHROMIUM_NOTICES = "438eec3367c72097014af514ec0b7ddb3c8cc0830f7f699ab396931ed96ee888"
APACHE_LICENSE = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
REACT_NOTICE = "da6d3703ed11cbe42bd212c725957c98da23cbff1998c05fa4b3d976d1a58e93"
ROLLDOWN_THIRD = "06ca95d152cebd84d9b67ca6db331a35918fc6a4958f7fb4c6f235a86f74f8e0"

# Independently recorded notice bytes for the currently reviewed Windows build.
# Include generated helpers even though the bundlers are development tools.
COMPONENTS = {
    "react": ("19.3.1", "MIT", "renderer", "LICENSE", REACT_NOTICE),
    "react-dom": ("19.3.1", "MIT", "renderer", "LICENSE", REACT_NOTICE),
    "scheduler": ("0.28.0", "MIT", "renderer", "LICENSE", REACT_NOTICE),
    "lucide-react": ("1.96.0", "ISC", "renderer", "LICENSE",
                     "b495047bd93a9b06913511076f504daba17d5bbeb3e0650f3bb53a4220329c57"),
    "electron": ("45.8.2", "MIT", "desktop", "LICENSE",
                 "5154e165bd6c2cc0cfbcd8916498c7abab0497923bafcd5cb07673fe8480087d"),
    "vite": ("8.4.6", "MIT", "generated-helper", "LICENSE.md",
             "32176de26c02f99a2f1b3e0a7f4c2bdc48b267ca54d08c3c4f95ab8a1376d56d"),
    "rolldown": ("1.6.0", "MIT", "generated-helper", "LICENSE",
                 "23ecfff35a5a2e80d92142f75228912c3b1abc4b5a8337a821ff4397e2f9f734"),
}
BUILD_LICENSES = {
    "(MIT OR CC0-1.0)", "(WTFPL OR MIT)", "0BSD", "Apache-2.0", "BSD-2-Clause",
    "BSD-3-Clause", "BlueOak-1.0.0", "ISC", "MIT", "MPL-2.0", "Python-2.0", "WTFPL", "WTFPL OR ISC",
}
REVIEW = [
    "Check the actual Electron and FFmpeg build, sources, notices and redistribution obligations.",
    "Review embedded CPython, Microsoft redistributable terms and Windows DLL provenance.",
    "Review NSIS installer, plug-ins and separately downloaded packaging tools before distribution.",
    "Reassess new imports, generated helpers and assets. Static scanning cannot identify every dependency.",
]


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def read_json(path: Path) -> dict:
    def unique(fields):
        value = dict(fields)
        require(len(value) == len(fields), f"Duplicate JSON field in {path.name}")
        return value
    obj = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    require(type(obj) is dict, f"Expected an object in {path.name}")
    return obj


def verified(path: Path, digest: str) -> bytes:
    content = path.read_bytes()
    require(sha256(content).hexdigest() == digest, f"Review changed upstream notice {path.name}")
    return content


def inventory(root: Path) -> list[dict]:
    pkg = read_json(root / "package.json")
    lock = read_json(root / "package-lock.json")
    entries = lock["packages"]
    require(lock["lockfileVersion"] == 3, "Unreviewed npm lock format")
    require(pkg["license"] == entries[""]["license"] == "Apache-2.0", "Check root license")
    require(pkg["devDependencies"] == entries[""]["devDependencies"], "Inconsistent direct requirements")
    require(not pkg.get("dependencies") and not pkg.get("optionalDependencies"), "Review runtime npm additions")
    require(all("node_modules/" + n in entries for n in pkg["devDependencies"]), "Missing direct lock entry")
    require(sha256((root / "LICENSE").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == APACHE_LICENSE,
            "Project license text changed")
    require((root / "NOTICE").stat().st_size > 0, "Missing project notice")
    rows = []
    for path, metadata in sorted(entries.items()):
        if not path:
            continue
        require(re.fullmatch(r"(?:node_modules/(?:@[\w.-]+/)?[\w.-]+/)*node_modules/(?:@[\w.-]+/)?[\w.-]+", path),
                "Unexpected package path")
        name = path.rsplit("node_modules/", 1)[1]
        license_id = metadata.get("license")
        require(license_id in BUILD_LICENSES, f"Review missing or new license for {name}")
        require(metadata.get("dev") is True, f"Review potential runtime package {name}")
        require(metadata["resolved"].startswith("https://registry.npmjs.org/"), f"Review source for {name}")
        algorithm, encoded = metadata["integrity"].split("-", 1)
        require(algorithm == "sha512" and len(base64.b64decode(encoded, validate=True)) == 64,
                f"Unexpected lock integrity metadata for {name}")
        component = COMPONENTS.get(name) if path == "node_modules/" + name else None
        if component:
            require((metadata["version"], license_id) == component[:2], f"Review changed component {name}")
            if component[2] == "renderer":
                require(set(metadata.get("dependencies", {})) <= COMPONENTS.keys(),
                        f"Review new renderer dependency of {name}")
        rows.append({"path": path, "name": name, "version": metadata["version"], "license": license_id,
                     "role": component[2] if component else "build-or-test", "optional": bool(metadata.get("optional"))})
    require(all(f"node_modules/{n}" in entries for n in COMPONENTS), "Missing renderer or desktop component")

    # Check ordinary static source imports without executing JavaScript or any npm scripts.
    modules = set()
    for source in [*(root / "ui/src").glob("*.ts*"), *(root / "desktop").glob("*.cjs")]:
        text = source.read_text(encoding="utf-8")
        for item in re.findall(r"""(?:\bfrom\s+|\b(?:import|require)\s*\(?\s*)['"]([@\w./:-]+)['"]""", text):
            if not item.startswith((".", "node:")):
                modules.add("/".join(item.split("/")[:2]) if item.startswith("@") else item.split("/")[0])
    require(modules <= COMPONENTS.keys(), "Review new desktop/renderer imports: " + ", ".join(sorted(modules - COMPONENTS.keys())))
    constants = {node.targets[0].id: node.value.value
                 for node in ast.parse((root / "scripts/runtime.py").read_text(encoding="utf-8")).body
                 if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
                 and isinstance(node.value, ast.Constant)}
    require((constants.get("VERSION"), constants.get("EXPECTED")) == (PYTHON, PYTHON_ARCHIVE),
            "Review changed CPython runtime")
    return rows


def expected_notices(root: Path) -> tuple[dict[str, bytes], dict[str, str]]:
    notices = {"Agent-Blackbox.txt": (root / "LICENSE").read_bytes(), "NOTICE.txt": (root / "NOTICE").read_bytes()}
    versions = {"python": PYTHON}
    for name, (version, license_id, _, filename, digest) in COMPONENTS.items():
        module = root / "node_modules" / name
        package = read_json(module / "package.json")
        require((package["name"], package["version"], package["license"]) == (name, version, license_id),
                f"Installed package mismatch for {name}")
        versions[name] = version
        notices[name + ".txt"] = verified(module / filename, digest)
    notices["rolldown-third-party.txt"] = verified(root / "node_modules/rolldown/THIRD-PARTY-LICENSE", ROLLDOWN_THIRD)
    notices["python.txt"] = verified(root / "out/runtime/LICENSE.txt", PYTHON_NOTICE)
    return notices, versions


def check_directory(directory: Path, notices: dict[str, bytes], versions: dict[str, str]) -> None:
    require({p.name for p in directory.iterdir()} == set(notices) | {"components.json"},
            "Expected complete component notice set")
    require(read_json(directory / "components.json") == versions, "Component versions do not match notices")
    for name, original in notices.items():
        require((directory / name).read_bytes() == original, f"Notice differs from source: {name}")


def audit(root: Path, mode: str) -> dict:
    entries = inventory(root)
    report = {
        "mode": mode, "lock_entries": len(entries),
        "distinct_versions": len({(p["name"], p["version"]) for p in entries}),
        "optional_entries": sum(p["optional"] for p in entries),
        "roles": dict(Counter(p["role"] for p in entries)),
        "expressions": dict(sorted(Counter(p["license"] for p in entries).items())),
        "notices_sha256": {}, "manual_review": REVIEW, "packages": entries,
    }
    if mode in ("staged", "packaged"):
        notices, versions = expected_notices(root)
        check_directory(root / "out/notices", notices, versions)
        report["notices_sha256"] = {key: sha256(value).hexdigest() for key, value in notices.items()}
    if mode == "packaged":
        dist = root / "node_modules/electron/dist"
        unpacked = root / "release/win-unpacked"
        check_directory(unpacked / "resources/notices", notices, versions)
        verified(unpacked / "resources/runtime/LICENSE.txt", PYTHON_NOTICE)
        require((dist / "version").read_text().strip() == versions["electron"], "Unexpected Electron distribution")
        verified(dist / "LICENSE", COMPONENTS["electron"][4])
        verified(unpacked / "LICENSE.electron.txt", COMPONENTS["electron"][4])
        verified(dist / "LICENSES.chromium.html", CHROMIUM_NOTICES)
        verified(unpacked / "LICENSES.chromium.html", CHROMIUM_NOTICES)
        report["notices_sha256"]["LICENSES.chromium.html"] = CHROMIUM_NOTICES
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", dest="mode", action="store_const", const="staged")
    group.add_argument("--packaged", dest="mode", action="store_const", const="packaged")
    parser.add_argument("--json", action="store_true", help="Emit the full lock inventory and notice digests")
    parser.set_defaults(mode="source")
    args = parser.parse_args()
    try:
        report = audit(ROOT, args.mode)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError) as error:
        detail = error.args[0] if isinstance(error, ValueError) and error.args else type(error).__name__
        print(f"License audit failed ({args.mode}): {detail}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("Local evidence checks passed:", args.mode)
        print(report["lock_entries"], "npm lock entries,", report["distinct_versions"], "name/version pairs")
        print(report["roles"])
        print(report["expressions"])
        for key, value in report["notices_sha256"].items():
            print(value, key)
        for item in REVIEW:
            print("Manual review:", item)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
