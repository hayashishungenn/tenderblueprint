import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import getproxies
import zipfile

from ..typesetting.build_inputs import digest
from ..workflow.state import ProjectError, ProjectLock, atomic_write_json, utc_now


REPO = "daugf2527/maiyulao-cad"
EXE = "maiyulao-cad.exe"
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError,
          ProjectError, zipfile.BadZipFile, RuntimeError, EOFError)


def _root():
    if (sys.platform == "win32" and platform.machine().lower() in {"amd64", "x86_64"}
            and os.environ.get("LOCALAPPDATA")):
        return Path(os.environ["LOCALAPPDATA"]) / "TenderBlueprint" / "maiyulao"
    return None


def _number(tag):
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ValueError("无效的 CAD 版本")
    return tuple(map(int, tag[1:].split(".")))


def _current(root):
    state = root / "current.json"
    if not state.exists():
        return None
    info = json.loads(state.read_bytes())
    _number(info["tag"])
    return info


def _binary(root, info):
    if info:
        binary = root / info["tag"] / EXE
        if binary.is_file() and digest(binary) == info["exe_sha256"]:
            return str(binary)
    return None


def managed_executable():
    root = _root()
    if root:
        try:
            return _binary(root, _current(root))
        except ERRORS:
            return None
    return None


def _gh(root, *args, timeout=8):
    gh = shutil.which("gh.exe")
    if not gh:
        raise FileNotFoundError("gh.exe")
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"}
    if proxy := getproxies().get("https"):
        env.setdefault("HTTPS_PROXY", proxy)
    return subprocess.run([gh, *args], cwd=root, check=True, timeout=timeout,
                          stdin=subprocess.DEVNULL, capture_output=True,
                          env=env).stdout


def _fetch(root, stage, release, name):
    asset, = [a for a in release["assets"] if a["name"] == name]
    checksum = asset["digest"]
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", checksum) or not 0 < asset["size"] <= 256 * 1024**2:
        raise ValueError("发布包缺少可信摘要或大小异常")
    path = stage / name
    cached = root / "downloads" / name
    if cached.is_file() and cached.stat().st_size == asset["size"] and digest(cached) == checksum[7:]:
        shutil.copyfile(cached, path)
    else:
        _gh(root, "release", "download", release["tag_name"], "--repo", "github.com/" + REPO,
            "--pattern", name, "--output", str(path), timeout=600)
    if path.stat().st_size != asset["size"] or digest(path) != checksum[7:]:
        raise ValueError("发布包校验失败")
    return path


def _probe(binary, tag):
    output = subprocess.run([str(binary), "--version"], check=True, timeout=15, cwd=binary.parent,
                            stdin=subprocess.DEVNULL, capture_output=True).stdout.decode()
    if not re.match(r"maiyulao-cad " + re.escape(tag[1:]) + r"(?:[-+\s]|$)", output):
        raise ValueError("卖鱼佬 CAD 版本与发布标签不符")


def _update(root):
    release = json.loads(_gh(root, "api", "--hostname", "github.com", f"repos/{REPO}/releases/latest"))
    tag = release["tag_name"]
    if release["draft"] or release["prerelease"]:
        raise ValueError("仅接受稳定版")
    version = _number(tag)
    with ProjectLock(root, purpose="cad-update"):
        current = _current(root)
        if current and version <= _number(current["tag"]):
            if not _binary(root, current):
                raise ValueError("当前 CAD 程序校验失败")
            return current["tag"]
        with tempfile.TemporaryDirectory(dir=root) as temp:
            stage = Path(temp)
            archive = _fetch(root, stage, release, f"maiyulao-cad-{tag}-windows-x86_64.zip")
            source = _fetch(root, stage, release, f"maiyulao_cad-{tag[1:]}.tar.gz")
            binary = stage / EXE
            with zipfile.ZipFile(archive) as z:
                member, = [m for m in z.infolist() if Path(m.filename).name == EXE]
                if not 0 < member.file_size <= 512 * 1024**2:
                    raise ValueError("CAD 可执行文件大小异常")
                with z.open(member) as src, binary.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
            _probe(binary, tag)
            info = dict(tag=tag, repository=REPO, exe_sha256=digest(binary),
                        source_sha256=digest(source), archive_sha256=digest(archive),
                        installed_at=utc_now(), previous=current["tag"] if current else None)
            target = root / tag
            if target.exists():
                if (not _binary(root, info) or digest(target / source.name) != info["source_sha256"]
                        or digest(target / archive.name) != info["archive_sha256"]):
                    raise ValueError("保留已有同名目录，请检查 CAD 文件")
            else:
                stage.rename(target)
            atomic_write_json(root / "current.json", info)
        return tag


def check_on_start():
    root = _root()
    if not root or os.environ.get("TENDERBLUEPRINT_CAD_OFFLINE") == "1":
        return
    try:
        if not (root / "enabled").is_file():
            return
        tag = _update(root)
        status = {"tag": tag, "ok": True}
    except ERRORS as exc:
        status = {"ok": False, "error": type(exc).__name__}
        print("卖鱼佬 CAD 更新检查未完成，沿用本机可用版本。", file=sys.stderr)
    try:
        atomic_write_json(root / "last-check.json", dict(status, checked_at=utc_now()))
    except OSError:
        print("无法写入 CAD 更新检查记录。", file=sys.stderr)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="启用当前用户的卖鱼佬 CAD 自动更新")
    parser.add_argument("--enable", action="store_true", required=True)
    parser.parse_args()
    home = _root()
    if not home:
        parser.error("需要 Windows x64")
    home.mkdir(parents=True, exist_ok=True)
    (home / "enabled").touch()
    result = check_on_start()
    print(json.dumps(result))
    sys.exit(0 if result and result["ok"] else 1)
