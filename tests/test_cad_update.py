import json
from pathlib import Path
import zipfile

import pytest

from tenderblueprint import cli
from tenderblueprint.ingest import cad_update as update


@pytest.fixture
def managed(tmp_path, monkeypatch):
    root = tmp_path / "managed"
    cache = root / "downloads"
    cache.mkdir(parents=True)
    (root / "enabled").touch()
    monkeypatch.setattr(update, "_root", lambda: root)
    monkeypatch.delenv("TENDERBLUEPRINT_CAD_OFFLINE", raising=False)
    monkeypatch.setattr(update, "_probe", lambda binary, tag: None)
    calls = []
    release = {}

    def publish(v):
        asset = cache / f"maiyulao-cad-v{v}-windows-x86_64.zip"
        with zipfile.ZipFile(asset, "w") as z:
            z.writestr("bin/" + update.EXE, v)
            z.writestr("../outside", "ignored")
        src = cache / f"maiyulao_cad-{v}.tar.gz"
        src.write_bytes(b"source")
        release.update(tag_name="v" + v, draft=False, prerelease=False, assets=[
            dict(name=p.name, size=p.stat().st_size, digest="sha256:" + update.digest(p))
            for p in (asset, src)])

    def github(directory, *args, **kwargs):
        calls.append(args)
        if args[0] != "api":
            raise OSError("offline")
        return json.dumps(release)

    publish("12.4.0")
    monkeypatch.setattr(update, "_gh", github)
    return root, publish, release, calls


def test_cli_checks_every_start(managed, capsys, monkeypatch):
    root, publish, release, calls = managed
    for arg in ("--version", "--help"):
        with pytest.raises(SystemExit) as exc:
            cli.main([arg])
        assert exc.value.code == 0
    assert len(calls) == 2 and not (root / "outside").exists()
    assert update.managed_executable() == str(root / "v12.4.0" / update.EXE)
    assert not capsys.readouterr().err
    publish("12.10.0")
    assert update.check_on_start()["tag"] == "v12.10.0"
    assert update._current(root)["previous"] == "v12.4.0"
    assert (root / "v12.4.0" / update.EXE).is_file()
    publish("12.9.0")
    assert update.check_on_start()["tag"] == "v12.10.0"
    monkeypatch.setenv("TENDERBLUEPRINT_CAD_OFFLINE", "1")
    assert update.check_on_start() is None and len(calls) == 4


@pytest.mark.parametrize("failure", ["bad_hash", "offline", "probe", "busy", "prerelease", "tag"])
def test_failed_upgrade_retains_previous(managed, monkeypatch, failure):
    root, publish, release, calls = managed
    assert update.check_on_start()["ok"]
    old = update.managed_executable()
    publish("12.5.0")
    if failure == "bad_hash":
        release["assets"][0]["digest"] = "sha256:" + "0"*64
        def corrupt(directory, *args, **kwargs):
            if args[0] == "api":
                return json.dumps(release)
            Path(args[-1]).write_bytes((root / "downloads" / args[-3]).read_bytes())
        monkeypatch.setattr(update, "_gh", corrupt)
    elif failure == "offline":
        def offline(*args):
            raise OSError()
        monkeypatch.setattr(update, "_gh", offline)
    elif failure == "probe":
        def wrong_version(*args):
            raise ValueError()
        monkeypatch.setattr(update, "_probe", wrong_version)
    elif failure == "busy":
        with update.ProjectLock(root):
            assert not update.check_on_start()["ok"]
            assert update.managed_executable() == old
        return
    elif failure == "prerelease":
        release["prerelease"] = True
    else:
        release["tag_name"] = "../bad"
    assert not update.check_on_start()["ok"]
    assert update.managed_executable() == old
    assert not (root / "v12.5.0").exists()


def test_no_consent_no_request(managed, monkeypatch, tmp_path):
    monkeypatch.setattr(update, "_root", lambda: tmp_path)
    assert update.check_on_start() is None
    assert not managed[-1]


def test_release_download_and_integrity(managed, monkeypatch):
    root, publish, release, calls = managed
    stored = {p.name: p.read_bytes() for p in (root / "downloads").iterdir()}
    for p in (root / "downloads").iterdir():
        p.write_bytes(b"partial")

    def github(directory, *args, **kwargs):
        if args[0] == "api":
            return json.dumps(release)
        assert args[:6] == ("release", "download", "v12.4.0", "--repo",
                            "github.com/daugf2527/maiyulao-cad", "--pattern")
        Path(args[-1]).write_bytes(stored[args[-3]])

    monkeypatch.setattr(update, "_gh", github)
    assert update.check_on_start()["ok"]
    exe = Path(update.managed_executable())
    exe.write_bytes(b"changed")
    assert update.managed_executable() is None
    assert not update.check_on_start()["ok"]
