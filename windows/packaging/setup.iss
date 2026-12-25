; Nova-Setup.exe: installs or updates Nova for the person running it, without administrator
; rights. Built from dist\Nova (build.ps1) with Inno Setup 6:
;   ISCC.exe /DVersion=0.3.0 windows\packaging\setup.iss      -> Nova-Setup.exe in the repo folder
;
; Your .env, data\ and config.toml are never overwritten and never removed: Inno only takes
; away files it installed, and config.toml is marked to stay.

#ifndef Version
  #error Pass the version: ISCC.exe /DVersion=0.3.0
#endif

[Setup]
; The id is how Windows knows a newer setup is the same program. Never change it.
AppId={{B0B6E0B4-6D0F-4C1B-9C1E-7A4F2D9E3C51}
AppName=Nova
AppVersion={#Version}
AppVerName=Nova {#Version}
AppPublisher=Kaiketsu Tech
AppPublisherURL=https://github.com/unexperiencedone/assistant-
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\Nova
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
; The name Nova holds while it runs (nova_windows\session.py): setup asks to quit it first.
AppMutex=NovaVoiceAssistant
SetupIconFile=..\..\assistant\ui\nova.ico
UninstallDisplayIcon={app}\Nova.exe
UninstallDisplayName=Nova
LicenseFile=..\..\LICENSE.md
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
Compression=lzma2
SolidCompression=yes
OutputDir=..\..
OutputBaseFilename=Nova-Setup

[Tasks]
Name: "login"; Description: "Start Nova when I sign in"
Name: "desktop"; Description: "Put Nova on the desktop"; Flags: unchecked

[Files]
Source: "..\..\dist\Nova\*"; DestDir: "{app}"; Excludes: "\config.toml,\data,.env"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\..\dist\Nova\config.toml"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
; The new defaults, to compare with yours.
Source: "..\..\dist\Nova\config.toml"; DestDir: "{app}"; DestName: "config.new.toml"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\Nova"; Filename: "{app}\Nova.exe"
Name: "{userdesktop}\Nova"; Filename: "{app}\Nova.exe"; Tasks: desktop

[Run]
Filename: "{app}\nova-cli.exe"; Parameters: "autostart install"; Tasks: login; Flags: runhidden; StatusMsg: "Setting Nova to start when you sign in..."
Filename: "{app}\Nova.exe"; Description: "Start Nova now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\nova-cli.exe"; Parameters: "autostart remove"; Flags: runhidden; RunOnceId: "autostart"
