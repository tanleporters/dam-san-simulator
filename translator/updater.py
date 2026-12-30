"""Self-update from GitHub at startup. Standard library only: it runs before the packages are imported,
so that `uv sync` can replace them."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.request
import zipfile
from pathlib import Path

REPOSITORY = "tanleporters/dam-san-simulator"
LATEST = f"https://api.github.com/repos/{REPOSITORY}/commits/main"
ARCHIVE = f"https://codeload.github.com/{REPOSITORY}/zip/"  # + commit
RAW = f"https://raw.githubusercontent.com/{REPOSITORY}/"  # + commit/path
SKIP_VARIABLE = "DAM_SAN_UPDATED"  # set for the restarted app so that it cannot update in a loop
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def fetch(url: str, timeout: float = 60) -> bytes:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github.sha",
                                                   "User-Agent": "dam-san-simulator"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def installed_version(root: Path) -> str:
    """Commit of the files in a ZIP install: written by the last update, else stamped into the archive
    by git (version.txt, export-subst). "" if unknown."""
    for name in (".installed_version", "version.txt"):
        path = root / name
        text = path.read_text(encoding="ascii").strip() if path.is_file() else ""
        if len(text) == 40:
            return text
    return ""


def run(root: Path, *command: str) -> str:
    done = subprocess.run(command, cwd=root, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=600, creationflags=NO_WINDOW)
    if done.returncode:
        raise RuntimeError(f"{' '.join(command[:3])}: {(done.stderr or done.stdout).strip()[-400:]}")
    return done.stdout.strip()


def sync_packages(root: Path):
    uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv.exe")
    run(root, uv, "sync", "--frozen")


def same_text(a: bytes, b: bytes) -> bool:
    return a.replace(b"\r\n", b"\n") == b.replace(b"\r\n", b"\n")


def install_archive(root: Path, target: str, fetch=fetch, sync=sync_packages):
    """Replace the program files with those of commit `target`; restores the old ones on any failure."""
    current = installed_version(root)
    archive = zipfile.ZipFile(io.BytesIO(fetch(ARCHIVE + target)))
    with tempfile.TemporaryDirectory() as temporary:
        new, backup = Path(temporary) / "new", Path(temporary) / "backup"
        archive.extractall(new)
        new = next(new.iterdir())  # the archive holds one folder
        changed = []
        for source in sorted(new.rglob("*")):
            relative = source.relative_to(new)
            old = root / relative
            if source.is_dir() or (old.is_file() and old.read_bytes() == source.read_bytes()):
                continue
            if relative == Path("config.toml") and old.is_file():
                # The user's settings win: replace only a file they never edited.
                if not current or not same_text(old.read_bytes(), fetch(f"{RAW}{current}/config.toml")):
                    shutil.copyfile(source, root / "config.toml.new")
                    continue
            changed.append(relative)
        replaced, added = [], []
        try:
            for relative in changed:
                old = root / relative
                if old.is_file():
                    (backup / relative).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(old, backup / relative)
                    replaced.append(relative)
                else:
                    added.append(relative)
                old.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(new / relative, old)
            if {Path("pyproject.toml"), Path("uv.lock")} & set(changed):
                sync(root)
        except BaseException:
            for relative in replaced:
                shutil.copyfile(backup / relative, root / relative)
            for relative in added:
                (root / relative).unlink(missing_ok=True)
            raise
    (root / ".installed_version").write_text(target, encoding="ascii")


def pending(root: Path, fetch=fetch) -> str:
    """The commit to update to, or "" if there is nothing to do."""
    latest = fetch(LATEST, 4).decode("ascii").strip()
    if (root / ".git").exists():  # a developer checkout is updated by git, and only when that is safe
        if run(root, "git", "branch", "--show-current") != "main" or run(root, "git", "status", "--porcelain"):
            return ""
        have = subprocess.run(["git", "merge-base", "--is-ancestor", latest, "HEAD"], cwd=root,
                              capture_output=True, creationflags=NO_WINDOW).returncode == 0
        return "" if have else latest
    return "" if latest == installed_version(root) else latest


def apply(root: Path, target: str):
    if (root / ".git").exists():
        before = run(root, "git", "rev-parse", "HEAD")
        run(root, "git", "pull", "--ff-only", "origin", "main")
        if run(root, "git", "diff", "--name-only", before, "HEAD", "--", "pyproject.toml", "uv.lock"):
            sync_packages(root)
    else:
        install_archive(root, target)


def log(root: Path, message: str):
    (root / "logs").mkdir(exist_ok=True)
    with open(root / "logs" / "update.log", "a", encoding="utf-8") as file:
        file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")


def enabled(root: Path) -> bool:
    try:
        config = tomllib.loads((root / "config.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return False  # the app reports a broken config itself
    return config.get("update", {}).get("auto", True)


def startup(root: Path) -> bool:
    """Update if a new version exists. True: the updated app was started and this process must exit."""
    if os.environ.pop(SKIP_VARIABLE, "") or not enabled(root):
        return False
    try:
        target = pending(root)
    except Exception as error:  # offline, rate limited, no git: start the installed version
        log(root, f"không kiểm tra được bản mới: {error}")
        return False
    if not target:
        return False

    import tkinter as tk
    from tkinter import messagebox
    import threading

    window = tk.Tk()
    window.title("Dam-san simulator")
    tk.Label(window, text="Đang cập nhật bản mới, vui lòng chờ…", padx=40, pady=24,
             font=("Segoe UI", 11)).pack()
    window.protocol("WM_DELETE_WINDOW", lambda: None)  # closing midway would leave half an update
    failure = []

    def work():
        try:
            apply(root, target)
        except Exception as error:
            failure.append(error)

    worker = threading.Thread(target=work)
    worker.start()
    while worker.is_alive():
        window.update()
        time.sleep(0.05)
    if failure:
        log(root, f"cập nhật lỗi: {failure[0]}")
        messagebox.showwarning("Dam-san simulator", f"Không cập nhật được, app chạy bản cũ.\n\n{failure[0]}")
        window.destroy()
        return False
    log(root, f"đã cập nhật lên {target}")
    window.destroy()
    subprocess.Popen([sys.executable, "-m", "translator"], cwd=root, env={**os.environ, SKIP_VARIABLE: "1"})
    return True
