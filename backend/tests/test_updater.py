"""Tests for the update checker and safe updater."""

import hashlib
import io
import stat
import subprocess
import zipfile

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app import updater


def _build_zip(files: dict[str, bytes], top: str = "zdrastes-path-of-assistant-abc123") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for rel, content in files.items():
            zf.writestr(f"{top}/{rel}", content)
    return buf.getvalue()


def test_is_newer_version():
    assert updater.is_newer_version("1.5.2", "1.5.1") is True
    assert updater.is_newer_version("v1.10.0", "1.9.9") is True
    assert updater.is_newer_version("v2.0", "1.9.9") is True
    assert updater.is_newer_version("v1.5.1", "1.5.1") is False
    assert updater.is_newer_version("1.5.0", "1.5.1") is False


def test_is_protected_path():
    assert updater.is_protected_path(".env") is True
    assert updater.is_protected_path("backend/.env") is True
    assert updater.is_protected_path("backend/data/sessions.db") is True
    assert updater.is_protected_path("backend/data/sessions.db-wal") is True
    assert updater.is_protected_path("backend/data/app_settings.json") is True
    assert updater.is_protected_path("backend/data/pob_builds/hero.xml") is True
    assert updater.is_protected_path("backend/data/debug.log") is True
    assert updater.is_protected_path("backend/.venv/Scripts/python.exe") is True
    assert updater.is_protected_path("frontend/node_modules/next/package.json") is True
    assert updater.is_protected_path("backend/app/main.py") is False
    assert updater.is_protected_path("frontend/src/app/page.tsx") is False


def test_downloads_stay_in_the_fork_and_allow_github_asset_delivery():
    tag = "v1.5.2"
    assert not updater._is_allowed_https_url("https://codeload.github.com/zdrastes/path-of-assistant/zip/refs/tags/v1.5.2", tag)
    assert not updater._is_allowed_https_url("https://github.com/zdrastes/path-of-assistant/archive/refs/tags/v1.5.2.zip", tag)
    assert updater._is_allowed_https_url("https://github.com/zdrastes/path-of-assistant/releases/download/v1.5.2/PathOfAssistant-win.zip", tag)
    for url in ("https://codeload.github.com/a/b/zip/refs/tags/v1.5.2",
                "https://github.com/ariftahab/path-of-assistant/archive/refs/tags/v1.5.2.zip",
                "https://github.com/zdrastes/path-of-assistant/archive/refs/tags/v9.0.0.zip",
                "http://github.com/zdrastes/path-of-assistant/archive/refs/tags/v1.5.2.zip",
                "https://evil.example/payload.zip"):
        assert not updater._is_allowed_https_url(url, tag)
    assert updater._is_allowed_https_url("https://release-assets.githubusercontent.com/github-production-release-asset/1/2", tag)


def test_safe_extract_and_apply_zip_preserves_protected_files(tmp_path):
    (tmp_path / "backend" / "data").mkdir(parents=True)
    (tmp_path / "backend" / ".env").write_text("SECRET=keep\n", encoding="utf-8")
    (tmp_path / "backend" / "data" / "sessions.db").write_bytes(b"db-keep")
    (tmp_path / "backend" / "requirements.txt").write_text("fastapi>=0.115.0\n", encoding="utf-8")

    payload = _build_zip(
        {
            "backend/app/main.py": b"# updated\n",
            "backend/requirements.txt": b"fastapi>=0.115.0\n",
            "backend/.env": b"SECRET=overwrite\n",
            "backend/data/sessions.db": b"db-wiped",
            "frontend/package.json": b'{"name": "fe"}',
        }
    )

    changed = updater._safe_extract_and_apply_zip(payload, tmp_path)
    assert changed == {"backend/app/main.py", "frontend/package.json"}
    assert (tmp_path / "backend" / "app" / "main.py").read_bytes() == b"# updated\n"
    assert (tmp_path / "backend" / ".env").read_text(encoding="utf-8") == "SECRET=keep\n"
    assert (tmp_path / "backend" / "data" / "sessions.db").read_bytes() == b"db-keep"


def test_safe_extract_rejects_traversal_and_symlinks(tmp_path):
    bad_traversal = _build_zip(
        {
            "backend/app/main.py": b"ok",
            "../escape.txt": b"bad",
        }
    )
    with pytest.raises(RuntimeError, match="unsafe file path"):
        updater._safe_extract_and_apply_zip(bad_traversal, tmp_path)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo("repo-123/backend/app/link.py")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(RuntimeError, match="symlink"):
        updater._safe_extract_and_apply_zip(buf.getvalue(), tmp_path)


def test_zip_update_is_undone_when_a_file_cannot_be_replaced(tmp_path, monkeypatch):
    (tmp_path / "backend" / "app").mkdir(parents=True)
    protected = {name:name.encode() for name in (
        "backend/data/sessions.db", "pob_builds/hero.xml", "backend/data/sale_history.merchant.json",
        "backend/data/sale_history.json", "backend/data/trade_price_state.craft.sqlite3",
        "backend/data/craft_weights.local.json", "merchant-extension/worker.js", "data/guide.json", "data/chat.json")}
    for name,value in protected.items():
        path=tmp_path/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(value)
    (tmp_path / "backend" / "app" / "main.py").write_bytes(b"old main")
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_bytes(b"old package")
    payload = _build_zip(
        {"backend/app/main.py": b"new", "backend/app/added.py": b"new", "frontend/package.json": b"new"}
    )
    real_replace = updater.os.replace

    def locked(src, dst):
        if str(dst).endswith("package.json"):
            raise PermissionError("file in use")
        real_replace(src, dst)

    monkeypatch.setattr(updater.os, "replace", locked)
    with pytest.raises(RuntimeError, match="was undone"):
        updater._safe_extract_and_apply_zip(payload, tmp_path)
    files = {f.relative_to(tmp_path).as_posix(): f.read_bytes() for f in tmp_path.rglob("*") if f.is_file()}
    assert files == {**protected, "backend/app/main.py": b"old main", "frontend/package.json": b"old package"}


def test_zip_update_removes_frontend_sources_the_release_dropped(tmp_path):
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "frontend" / "src" / "Old.tsx").write_bytes(b"old")
    (tmp_path / "my-notes.txt").write_bytes(b"mine")
    payload = _build_zip({"backend/app/main.py": b"x", "frontend/package.json": b"{}"})
    assert "frontend/src/Old.tsx" in updater._safe_extract_and_apply_zip(payload, tmp_path)
    assert not (tmp_path / "frontend" / "src" / "Old.tsx").exists()
    assert (tmp_path / "my-notes.txt").exists()


def _git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd, check=True, capture_output=True,
    )


@pytest.fixture
def git_copy(tmp_path, monkeypatch):
    """A clone behind a release, with another unreleased commit on main."""
    origin, copy = tmp_path / "origin", tmp_path / "copy"
    origin.mkdir()
    _git(origin, "init", "-b", "main")
    (origin / "a.txt").write_text("1", encoding="utf-8")
    _git(origin, "add", ".")
    _git(origin, "commit", "-m", "one")
    _git(tmp_path, "clone", str(origin), str(copy))
    (origin / "backend/app").mkdir(parents=True)
    (origin / "backend/app/main.py").write_text('version="1.5.2"\n', encoding="utf-8")
    _git(origin, "add", "backend/app/main.py")
    (origin / "a.txt").write_text("2", encoding="utf-8")
    _git(origin, "commit", "-am", "two")
    _git(origin, "tag", "v1.5.2")
    (origin / "a.txt").write_text("3", encoding="utf-8")
    _git(origin, "commit", "-am", "unreleased")
    monkeypatch.setattr(updater, "GITHUB_REPO_URL", str(origin))
    return copy


def test_git_update_pulls_only_the_selected_tag_and_ignores_untracked_files(git_copy):
    (git_copy / "mine.txt").write_text("x", encoding="utf-8")
    assert updater._apply_git_update(git_copy, "v1.5.2") == {"a.txt", "backend/app/main.py"}
    assert (git_copy / "a.txt").read_text(encoding="utf-8") == "2"
    with pytest.raises(RuntimeError, match="nothing new"):
        updater._apply_git_update(git_copy, "v1.5.2")


def test_git_update_refuses_local_changes_and_other_branches(git_copy):
    (git_copy / "a.txt").write_text("edited", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Local git changes"):
        updater._apply_git_update(git_copy, "v1.5.2")
    _git(git_copy, "checkout", "-b", "feature")
    with pytest.raises(RuntimeError, match="'feature'"):
        updater._apply_git_update(git_copy, "v1.5.2")


@pytest.mark.parametrize("problem", ["version", "protected"])
def test_git_release_must_be_verified_before_fast_forward(git_copy, problem):
    origin = git_copy.parent / "origin"
    if problem == "protected":
        (origin / "backend/data").mkdir()
        (origin / "backend/data/app_settings.json").write_text("{}", encoding="utf-8")
        (origin / "backend/app/main.py").write_text('version="1.6.0"\n', encoding="utf-8")
        _git(origin, "add", "backend")
        _git(origin, "commit", "-m", "protected")
    _git(origin, "tag", "v1.6.0")
    head = (git_copy / ".git/refs/heads/main").read_bytes()
    with pytest.raises(RuntimeError, match=problem):
        updater._apply_git_update(git_copy, "v1.6.0")
    assert (git_copy / ".git/refs/heads/main").read_bytes() == head
    assert (git_copy / "a.txt").read_text(encoding="utf-8") == "1"
    assert not (git_copy / "backend").exists()


def test_git_update_refuses_unrelated_remote(git_copy):
    _git(git_copy, "remote", "set-url", "origin", "https://github.com/ariftahab/path-of-assistant.git")
    with pytest.raises(RuntimeError, match="origin"):
        updater._apply_git_update(git_copy, "v1.5.2")


def test_post_update_installs_new_npm_packages_before_building(tmp_path, monkeypatch):
    (tmp_path / "frontend" / "node_modules").mkdir(parents=True)
    ran = []
    monkeypatch.setattr(updater.shutil, "which", lambda name: name)
    monkeypatch.setattr(
        updater, "_run_cmd",
        lambda cmd, *_a, **_kw: ran.append(cmd[1]) or subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    assert updater._post_update_steps(tmp_path, {"frontend/package-lock.json"}) == []
    assert ran == ["ci", "run"]
    ran.clear()
    updater._post_update_steps(tmp_path, {"frontend/src/a.tsx"})
    assert ran == ["run"]


def test_windows_leaves_pip_to_the_launcher(tmp_path, monkeypatch):
    monkeypatch.setattr(updater.sys, "platform", "win32")
    monkeypatch.setattr(updater, "_run_cmd", lambda *_a, **_kw: pytest.fail("pip must not run in the server"))
    updater._post_update_steps(tmp_path, {"backend/requirements.txt"})
    flag = tmp_path / updater.RESTART_FLAG
    assert flag.read_text(encoding="utf-8") == "pip"
    updater.clear_restart_flag(tmp_path)
    assert flag.exists()
    flag.write_text("restart", encoding="utf-8")
    updater.clear_restart_flag(tmp_path)
    assert not flag.exists()


def test_update_route_blocks_cross_origin():
    client = TestClient(main_mod.app)
    res = client.post("/api/update", headers={"Origin": "https://evil.example"})
    assert res.status_code == 403
    res_restart = client.post("/api/update/restart", headers={"Origin": "https://evil.example"})
    assert res_restart.status_code == 403
    res_on_close = client.post("/api/update/on-close", headers={"Origin": "https://evil.example"})
    assert res_on_close.status_code == 403


def test_trigger_restart_checks_flag_platform_and_spawns_launcher(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "_last_restart_ts", 0.0)
    monkeypatch.setattr(updater.sys, "platform", "win32")
    spawned = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **kw: spawned.append((cmd, kw)))

    assert updater.trigger_restart(tmp_path)["status"] == "not_pending"

    flag = tmp_path / updater.RESTART_FLAG
    flag.parent.mkdir(parents=True)
    flag.write_text("restart", encoding="utf-8")
    assert updater.trigger_restart(tmp_path)["status"] == "unsupported"

    launcher = tmp_path / "launch_app.ps1"
    launcher.write_text("# launcher\n", encoding="utf-8")
    main_py = tmp_path / "backend" / "app" / "main.py"
    main_py.parent.mkdir(parents=True)
    main_py.write_text('version="1.8.2"\n', encoding="utf-8")

    # On Linux without launch_app.sh, restart is unsupported
    monkeypatch.setattr(updater.sys, "platform", "linux")
    assert updater.can_restart(tmp_path) is False
    assert updater.trigger_restart(tmp_path)["status"] == "unsupported"

    # With launch_app.sh on Linux, restart spawns bash launch_app.sh --no-browser
    sh_launcher = tmp_path / "launch_app.sh"
    sh_launcher.write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    assert updater.can_restart(tmp_path) is True
    res_linux = updater.trigger_restart(tmp_path)
    assert res_linux["status"] == "restarting" and res_linux["target_version"] == "1.8.2"
    assert len(spawned) == 1
    cmd_l, kw_l = spawned[0]
    assert str(sh_launcher) in cmd_l and "--no-browser" in cmd_l
    assert kw_l["start_new_session"] is True and kw_l["close_fds"] is True

    # Immediate duplicate trigger is blocked by cooldown
    assert updater.trigger_restart(tmp_path)["status"] == "busy"

    # Reset cooldown and verify Windows launcher
    monkeypatch.setattr(updater, "_last_restart_ts", 0.0)
    spawned.clear()
    monkeypatch.setattr(updater.sys, "platform", "win32")
    monkeypatch.setattr(updater.shutil, "which", lambda name: name)
    assert updater.can_restart(tmp_path) is True
    res = updater.trigger_restart(tmp_path)
    assert res["status"] == "restarting" and res["target_version"] == "1.8.2"
    assert len(spawned) == 1
    cmd, kw = spawned[0]
    assert str(launcher) in cmd and "-NoBrowser" in cmd
    assert kw["cwd"] == str(tmp_path) and kw["close_fds"] is True


def test_restart_route_maps_status_codes(monkeypatch):
    client = TestClient(main_mod.app)
    monkeypatch.setattr(
        main_mod, "trigger_restart", lambda: {"status": "not_pending", "message": "No restart is pending.", "target_version": None}
    )
    assert client.post("/api/update/restart").status_code == 409

    monkeypatch.setattr(
        main_mod, "trigger_restart", lambda: {"status": "restarting", "message": "Restarting…", "target_version": "1.8.2"}
    )
    res = client.post("/api/update/restart")
    assert res.status_code == 200 and res.json() == {"restarting": True, "target_version": "1.8.2"}


def test_manual_install_must_confirm_the_displayed_fork_release(monkeypatch):
    client = TestClient(main_mod.app)
    calls = []

    async def apply(version, *, expected_release):
        calls.append(expected_release)
        return {"status": "updated"}

    monkeypatch.setattr(main_mod, "apply_update", apply)
    assert client.post("/api/update").status_code == 422
    assert client.post("/api/update", json={"release_url": "https://github.com/ariftahab/path-of-assistant/releases/tag/v1.11.1"}).status_code == 409
    own = "https://github.com/zdrastes/path-of-assistant/releases/tag/v1.11.2"
    assert client.post("/api/update", json={"release_url": own}).status_code == 200
    assert calls == [own]


def test_old_tabs_cannot_trigger_an_update_on_close():
    client = TestClient(main_mod.app)
    assert client.post("/api/update/on-close").json() == {"scheduled": False}


@pytest.mark.anyio
async def test_manual_install_refuses_if_the_version_changed(tmp_path, monkeypatch):
    async def latest(version):
        return {"version": "1.5.3", "html_url": f"{updater.GITHUB_REPO_URL}/releases/tag/v1.5.3"}, None

    monkeypatch.setattr(updater, "_fetch_latest_release", latest)
    result = await updater.apply_update("1.5.1", root=tmp_path, expected_release=f"{updater.GITHUB_REPO_URL}/releases/tag/v1.5.2")
    assert result["status"] == "failed" and "changed" in result["message"]


def test_zip_wrong_version_leaves_local_files_untouched(tmp_path):
    payload = _build_zip({"backend/app/main.py": b'version="1.11.1"\n', "frontend/package.json": b"{}"})
    with pytest.raises(RuntimeError, match="version"):
        updater._extract_and_apply_zip(payload, tmp_path, expected_version="1.12.0")
    assert not (tmp_path / "backend").exists()


def test_zip_accepts_equivalent_release_versions(tmp_path):
    payload = _build_zip({"backend/app/main.py": b'version="2.0.0"\n', "frontend/package.json": b"{}"})
    updater._extract_and_apply_zip(payload, tmp_path, expected_version="2.0")
    assert updater.version_on_disk(tmp_path) == "2.0.0"


@pytest.mark.anyio
async def test_release_check_rejects_another_repository(monkeypatch):
    requested = []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def head(self, url, **kwargs):
            requested.append(url)
            return updater.httpx.Response(302, headers={"location": "/ariftahab/path-of-assistant/releases/tag/v1.11.1"})

    monkeypatch.setattr(updater.httpx, "AsyncClient", FakeClient)
    release, error = await updater._fetch_latest_release("1.10.3")
    assert release is None and error
    assert requested == ["https://github.com/zdrastes/path-of-assistant/releases/latest"]


@pytest.mark.anyio
async def test_apply_update_zip_end_to_end(tmp_path, monkeypatch):
    updater._status_cache.clear()
    payload = _build_zip(
        {
            "backend/app/main.py": b'version="1.5.2"\n',
            "backend/requirements.txt": b"fastapi>=0.115.0\n",
            "frontend/package.json": b'{"name": "fe"}',
        }
    )

    async def fake_fetch(_current):
        return (
            {
                "tag_name": "v1.5.2",
                "version": "1.5.2",
                "html_url": "https://github.com/zdrastes/path-of-assistant/releases/tag/v1.5.2",
                "zipball_url": "https://github.com/zdrastes/path-of-assistant/archive/refs/tags/v1.5.2.zip",
            },
            None,
        )

    async def fake_download(_url, _current, tag):
        assert tag == "v1.5.2"
        if _url.endswith("/SHA256SUMS"):
            return f"{hashlib.sha256(payload).hexdigest()}  PathOfAssistant-win.zip\n".encode()
        return payload

    monkeypatch.setattr(updater, "_fetch_latest_release", fake_fetch)
    monkeypatch.setattr(updater, "_download_zipball", fake_download)
    monkeypatch.setattr(updater.shutil, "which", lambda _name: None)

    result = await updater.apply_update("1.5.1", root=tmp_path)
    assert result["status"] == "updated"
    assert result["method"] == "zip"
    assert result["version"] == "1.5.2"
    assert result["restart_required"] is True
    assert (tmp_path / "backend" / "app" / "main.py").read_bytes() == b'version="1.5.2"\n'

    # Until the restart, the old server must not offer or run the same update again
    status = await updater.check_update_status("1.5.1", root=tmp_path)
    assert status["state"] == "restart_pending" and status["latest"] == "1.5.2"
    again = await updater.apply_update("1.5.1", root=tmp_path)
    assert again["status"] == "failed" and "already installed" in again["message"]


@pytest.mark.anyio
@pytest.mark.parametrize("disk_version", ["1.5.2", "1.5.3"])
async def test_files_changed_outside_app_require_restart_without_update_steps(tmp_path, monkeypatch, disk_version):
    main_py = tmp_path / "backend" / "app" / "main.py"
    main_py.parent.mkdir(parents=True)
    main_py.write_text(f'version="{disk_version}"', encoding="utf-8")

    async def fake_fetch(_current):
        return {"version": "1.5.2", "html_url": f"{updater.GITHUB_REPO_URL}/releases/tag/v1.5.2"}, None

    monkeypatch.setattr(updater, "_fetch_latest_release", fake_fetch)
    monkeypatch.setattr(updater, "_post_update_steps", lambda *args: pytest.fail("unverified local files"))
    result = await updater.apply_update("1.5.1", root=tmp_path)
    assert result["status"] == "failed" and "restart" in result["message"].lower()
    assert not updater.restart_pending(tmp_path)



@pytest.mark.anyio
async def test_apply_update_prefers_release_asset_with_prebuilt_frontend(tmp_path, monkeypatch):
    updater._status_cache.clear()
    # Existing stale built chunk that should be removed when the new prebuilt frontend/out arrives
    (tmp_path / "frontend" / "out" / "_next").mkdir(parents=True)
    (tmp_path / "frontend" / "out" / "_next" / "old-chunk.js").write_bytes(b"old")
    (tmp_path / "frontend" / "out" / "index.html").write_bytes(b"<html>old</html>")

    payload = _build_zip(
        {
            "backend/app/main.py": b'version="1.8.0"\n',
            "backend/requirements.txt": b"fastapi>=0.115.0\n",
            "frontend/package.json": b'{"name": "fe"}',
            "frontend/src/app/page.tsx": b"export default function Page() { return null; }\n",
            "frontend/out/index.html": b"<html>new</html>",
            "frontend/out/_next/new-chunk.js": b"new",
        },
        top="PathOfAssistant",
    )

    asset_url = "https://github.com/zdrastes/path-of-assistant/releases/download/v1.8.0/PathOfAssistant-win.zip"

    async def fake_fetch(_current):
        return (
            {
                "tag_name": "v1.8.0",
                "version": "1.8.0",
                "html_url": "https://github.com/zdrastes/path-of-assistant/releases/tag/v1.8.0",
                "asset_url": asset_url,
                "zipball_url": "https://github.com/zdrastes/path-of-assistant/archive/refs/tags/v1.8.0.zip",
            },
            None,
        )

    downloaded: list[str] = []

    async def fake_download(url, _current, tag):
        assert tag == "v1.8.0"
        downloaded.append(url)
        if url.endswith("/SHA256SUMS"):
            return f"{hashlib.sha256(payload).hexdigest()}  PathOfAssistant-win.zip\n".encode()
        return payload

    monkeypatch.setattr(updater, "_fetch_latest_release", fake_fetch)
    monkeypatch.setattr(updater, "_download_zipball", fake_download)
    monkeypatch.setattr(updater.shutil, "which", lambda _name: None)

    result = await updater.apply_update("1.7.6", root=tmp_path)
    assert downloaded == [asset_url, asset_url.rsplit("/", 1)[0] + "/SHA256SUMS"]
    assert result["status"] == "updated"
    assert result["version"] == "1.8.0"
    assert result["warnings"] == []  # no "npm not found" warning when frontend/out was bundled
    assert (tmp_path / "frontend" / "out" / "index.html").read_bytes() == b"<html>new</html>"
    assert (tmp_path / "frontend" / "out" / "_next" / "new-chunk.js").read_bytes() == b"new"
    assert not (tmp_path / "frontend" / "out" / "_next" / "old-chunk.js").exists()


def test_source_only_zip_keeps_existing_frontend_out(tmp_path):
    (tmp_path / "frontend" / "out").mkdir(parents=True)
    (tmp_path / "frontend" / "out" / "index.html").write_bytes(b"<html>keep</html>")
    payload = _build_zip({"backend/app/main.py": b"x", "frontend/package.json": b"{}"})
    changed, prebuilt = updater._extract_and_apply_zip(payload, tmp_path)
    assert prebuilt is False
    assert "frontend/out/index.html" not in changed
    assert (tmp_path / "frontend" / "out" / "index.html").read_bytes() == b"<html>keep</html>"


@pytest.mark.anyio
async def test_apply_update_fails_closed_when_asset_returns_404(tmp_path, monkeypatch):
    updater._status_cache.clear()
    payload = _build_zip(
        {
            "backend/app/main.py": b'version="1.8.0"\n',
            "frontend/package.json": b'{"name": "fe"}',
        }
    )
    asset_url = "https://github.com/zdrastes/path-of-assistant/releases/download/v1.8.0/PathOfAssistant-win.zip"
    zipball_url = "https://github.com/zdrastes/path-of-assistant/archive/refs/tags/v1.8.0.zip"

    async def fake_fetch(_current):
        return (
            {
                "tag_name": "v1.8.0",
                "version": "1.8.0",
                "html_url": "https://github.com/zdrastes/path-of-assistant/releases/tag/v1.8.0",
                "asset_url": asset_url,
                "zipball_url": zipball_url,
            },
            None,
        )

    attempted: list[str] = []

    async def fake_download(url, _current, tag):
        assert tag == "v1.8.0"
        attempted.append(url)
        if url == asset_url:
            raise updater._DownloadNotFoundError("Download failed (HTTP 404).")
        return payload

    monkeypatch.setattr(updater, "_fetch_latest_release", fake_fetch)
    monkeypatch.setattr(updater, "_download_zipball", fake_download)
    monkeypatch.setattr(updater.shutil, "which", lambda _name: None)

    result = await updater.apply_update("1.7.6", root=tmp_path)
    assert attempted == [asset_url]
    assert result["status"] == "failed"
    assert not (tmp_path / "backend/app/main.py").exists()


@pytest.mark.anyio
async def test_bad_release_digest_leaves_local_files_untouched(tmp_path, monkeypatch):
    async def latest(_current):
        return {"version": "1.8.0", "html_url": f"{updater.GITHUB_REPO_URL}/releases/tag/v1.8.0"}, None

    async def invalid(url, _current, tag):
        if url.endswith("/SHA256SUMS"):
            return b"0" * 64 + b"  PathOfAssistant-win.zip\n"
        return b"wrong bytes"

    monkeypatch.setattr(updater, "_fetch_latest_release", latest)
    monkeypatch.setattr(updater, "_download_zipball", invalid)
    result = await updater.apply_update("1.7.6", root=tmp_path)
    assert result["status"] == "failed" and "SHA256SUMS" in result["message"]
    assert not list(tmp_path.iterdir())


@pytest.mark.anyio
async def test_fetch_latest_release_uses_web_redirect_without_github_api(monkeypatch):
    requested: list[tuple[str, str]] = []

    class FakeResp:
        def __init__(self, status_code: int, location: str = "", url: str = ""):
            self.status_code = status_code
            self.headers = {"location": location} if location else {}
            self.url = url

    class FakeClient:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def head(self, url, **_kw):
            requested.append(("HEAD", url))
            return FakeResp(302, location="https://github.com/zdrastes/path-of-assistant/releases/tag/v1.8.0")

    monkeypatch.setattr(updater.httpx, "AsyncClient", FakeClient)
    release, err = await updater._fetch_latest_release("1.7.6")
    assert err is None
    assert release is not None
    assert requested == [("HEAD", "https://github.com/zdrastes/path-of-assistant/releases/latest")]
    assert all("api.github.com" not in u for _, u in requested)
    assert release["tag_name"] == "v1.8.0"
    assert release["version"] == "1.8.0"
    assert release["html_url"] == "https://github.com/zdrastes/path-of-assistant/releases/tag/v1.8.0"
    assert release["asset_url"] == "https://github.com/zdrastes/path-of-assistant/releases/download/v1.8.0/PathOfAssistant-win.zip"
    assert "zipball_url" not in release


@pytest.mark.anyio
async def test_fetch_latest_release_handles_no_releases_and_405_fallback(monkeypatch):
    class FakeResp:
        def __init__(self, status_code: int, location: str = ""):
            self.status_code = status_code
            self.headers = {"location": location} if location else {}
            self.url = ""

    class NoReleasesClient:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def head(self, _url, **_kw):
            return FakeResp(302, location="https://github.com/zdrastes/path-of-assistant/releases")

    monkeypatch.setattr(updater.httpx, "AsyncClient", NoReleasesClient)
    release, err = await updater._fetch_latest_release("1.7.6")
    assert release is None and err == "No releases found."

    class Head405Client:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def head(self, _url, **_kw):
            return FakeResp(405)

        async def get(self, _url, **_kw):
            return FakeResp(302, location="/zdrastes/path-of-assistant/releases/tag/v1.9.0")

    monkeypatch.setattr(updater.httpx, "AsyncClient", Head405Client)
    release, err = await updater._fetch_latest_release("1.7.6")
    assert err is None and release is not None and release["version"] == "1.9.0"
