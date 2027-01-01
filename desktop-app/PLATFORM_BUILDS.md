# Windows and Linux builds

The Windows release is built on Windows with Python 3.12, Nuitka, and Inno Setup:

```powershell
./BUILD_WINDOWS.cmd
powershell -ExecutionPolicy Bypass -File ./SIGN_WINDOWS.ps1
powershell -ExecutionPolicy Bypass -File ./BUILD_MSIX.ps1
```

The EXE and Inno installer are signed with the configured Artifact Signing profile. The MSIX is intentionally unsigned for Partner Center submission.

The Linux release is built in a Python 3.12 Debian 12 container. On Windows, start Docker Desktop and run:

```powershell
./BUILD_LINUX.ps1
```

It produces an x86_64 `.deb`, a portable `.tar.gz`, and `SHA256SUMS` under `dist/linux`. The `.deb` targets Debian 12 and Ubuntu 24.04 or newer. After launching the app, open `http://127.0.0.1:8765` in a browser.

The GitHub Actions workflow `.github/workflows/build-linux.yml` builds Linux packages in Docker when manually dispatched or when a `v*` tag is pushed. Artifacts are attached to the workflow run.

The desktop server listens only on `127.0.0.1:8765`. Linux builds do not include MetaTrader 5 terminal integration; MQL5 source export remains available.
