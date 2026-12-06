# Webable — Windows desktop build

Packages Webable as a Windows app (no Docker): `Webable.exe`, a portable zip and an Inno Setup installer.
This folder holds **only the packaging**. The app itself always comes from the repository's `app/`,
so there's no second copy to keep in sync.

## The easy way: the `generate_exe` button

Admins see a **⧉ generate_exe** button in the app's top bar. Clicking it twice (the first click only
arms it, because publishing is public) does the whole release:

1. starts the `webable-win11-build` VirtualBox VM (the VirtualBox window opens),
2. copies the **committed** code in, builds the exe + installer, installs it silently, launches it
   and checks it serves pages,
3. copies the installer to `dist/windows/` and publishes a GitHub release
   `Verified_Releases_<version>` ("Windows.exe - Version <version>") with the installer attached and
   the "Current release" notes from `update.md`,
4. shuts the VM down again.

It refuses to start if that release already exists (bump `VERSION` first) or if your latest commit
isn't pushed. Progress shows next to the button; the full log is `data/.release-last.log`.

**One-time setup** on the computer that has the VM:

```bash
make install-release-helper     # systemd *user* service; runs as you, not root
```

## From the terminal

```bash
make windows-exe       # build + test your *uncommitted* code in the VM -> dist/windows/ (no release)
make windows-release   # same as the button: committed code -> GitHub release
```

`scripts/windows/vm-build.sh` does the work. Settings (VM name, SSH port/key, headless mode) are at
the top of that script.

## How it's put together

| Path | What |
|------|------|
| `scripts/windows/stage.sh` | Builds the tree Windows compiles: `packaging/windows/*` + `app/` + `webapp.py` + `VERSION` + `update.md` |
| `vm/build-and-test.ps1` | Runs in the VM: build, silent install, launch, probe `http://127.0.0.1:17890` |
| `tools/build.ps1` | The PyInstaller + Inno Setup build (also usable by hand on any Windows PC) |
| `webable.spec`, `webable-debug.spec` | PyInstaller specs (release = no console; debug = console + tracebacks) |
| `windows_launcher.py`, `windows/` | Desktop entry point: starts uvicorn on 127.0.0.1, opens the browser, small "running" window |
| `installer/WebableSetup.iss` | Inno Setup script |
| `requirements-windows.txt` | Pinned dependencies known to bundle cleanly with PyInstaller 6.11 |

## Building by hand on a Windows PC

On Linux/macOS, stage the tree first: `bash scripts/windows/stage.sh /tmp/webable-win --worktree`,
copy that folder to Windows, then in PowerShell inside it:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\tools\build.ps1 -Debug       # console build — run this first if something's wrong
.\tools\build.ps1              # release build -> dist\Webable\Webable.exe + portable zip
.\tools\build.ps1 -Installer   # release + installer -> dist\installer\Webable-Setup-<version>.exe
```

Needs Python 3.12 (with Tcl/Tk) and, for `-Installer`, Inno Setup 6.

## Troubleshooting

- Log: `%LOCALAPPDATA%\Webable\logs\webable.log` (the debug build also prints to its console).
- `python scripts\verify_bundle.py` checks `app/templates`, `app/static` and `VERSION` made it into `dist\`.
- Why uvicorn runs on a `WindowsSelectorEventLoopPolicy` loop in a thread: on Windows + PyInstaller,
  `asyncio.run()` in a non-main thread can exit silently ("Server did not become ready in time").
