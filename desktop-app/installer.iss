#ifndef AppVersion
  #define AppVersion "0.2.2.3"
#endif
#ifndef AppExe
  #define AppExe "Synbai-Nexus-Free-Forever-0.2.2.3-win-x64.exe"
#endif

[Setup]
AppId={{B1A818D4-09F9-4B8E-83A0-C7F4B2D85221}
AppName=Synbai Nexus Free Forever
AppVersion={#AppVersion}
AppPublisher=PLOESTEANU DAN VICTOR PFA
DefaultDirName={localappdata}\Programs\Synbai Nexus Free Forever
DefaultGroupName=Synbai Nexus Free Forever
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist\release
OutputBaseFilename=Synbai-Nexus-Free-Forever-Setup-{#AppVersion}-win-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe}
CloseApplications=yes
RestartApplications=no

[Files]
Source: "dist\nuitka\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Synbai Nexus Free Forever"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\Synbai Nexus Free Forever"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch Synbai Nexus Free Forever"; Flags: postinstall nowait skipifsilent
