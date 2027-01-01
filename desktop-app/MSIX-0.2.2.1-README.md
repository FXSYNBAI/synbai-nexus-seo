# Microsoft Store MSIX — SYNBAI Nexus 0.2.2.1

Package output: `dist\msix\SYNBAI-Nexus-0.2.2.1-x64.msix`

Partner Center identity used in the manifest:

- Name: `PLOESTEANUDANVICTORPFA.SynbaiNexus`
- Publisher: `CN=D5CE8D07-29FA-41D0-8F80-CE121122EAFC`
- Publisher display name: `PLOESTEANU DAN VICTOR PFA`
- Architecture: x64
- Minimum OS: Windows Desktop 10.0.19041.0
- Capability: `runFullTrust`

The package was built from the Azure Artifact Signing signed executable in `dist\release`. MakeAppx created and unpacked the MSIX successfully; the unpacked executable hash was checked against the signed source executable. The outer MSIX is intentionally unsigned for Store submission. Partner Center signs Store packages after certification.

To rebuild after producing/signing the Windows 0.2.2.1 executable, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\BUILD_MSIX.ps1
```

To submit, open Partner Center → Apps and games → Synbai Nexus → Start update → Packages and upload `dist\msix\SYNBAI-Nexus-0.2.2.1-x64.msix`. Do not upload the `.msix` to the public website as a directly installable package; it is intended for Store submission.
