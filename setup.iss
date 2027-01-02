; Script generated for Prism Desktop
; Requires Inno Setup: https://jrsoftware.org/isdl.php

#define MyAppName "Prism Desktop"
; CI passes the version with /DMyAppVersion=<x>; local builds use this one.
#ifndef MyAppVersion
  #define MyAppVersion "2.0.1"
#endif
#define MyAppPublisher "Lasse Lian"
#define MyAppExeName "PrismDesktop.exe"

[Setup]
; NOTE: The value of AppId uniquely identifies this application. Do not use the same AppId value in installers for other applications.
; (To generate a new GUID, click Tools | Generate GUID inside the IDE.)
AppId={{D3FAC2A3-1A2B-4C3D-5E6F-789012345678}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=installer
#ifdef Arm64
OutputBaseFilename=PrismDesktopSetup-arm64
ArchitecturesAllowed=arm64
#else
OutputBaseFilename=PrismDesktopSetup
#endif
Compression=lzma
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
CloseApplicationsFilter=PrismDesktop.exe
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
; Name: "norwegian"; MessagesFile: "compiler:Languages\Norwegian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startup"; Description: "Start {#MyAppName} with Windows"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; IMPORTANT: Ensure you run 'python build_exe.py' BEFORE compiling this script
; NOTE: onedir build — copy the entire dist\PrismDesktop\ folder
Source: "dist\PrismDesktop\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; NOTE: We do NOT bundle config.json so that new installs start fresh (or use AppData)

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
; No skipifsilent: the in-app auto-updater runs this installer with /VERYSILENT
; and relies on this entry to relaunch the app afterward (see auto_updater.py).
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall

[Registry]
; Start with Windows logic
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#MyAppName}"; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletevalue; Tasks: startup
; Notification identity: name and icon in toasts and in Settings > Notifications from
; the first run on, removed again on uninstall. The app writes the same values at
; runtime as a fallback for source and portable runs.
Root: HKCU; Subkey: "Software\Classes\AppUserModelId\com.prismdesktop.app"; ValueType: string; ValueName: "DisplayName"; ValueData: "{#MyAppName}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\AppUserModelId\com.prismdesktop.app"; ValueType: string; ValueName: "IconUri"; ValueData: "{app}\_internal\icon.png"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  { The in-app updater starts this installer and quits Prism about 1.5 s
    later. Give it that time to exit cleanly (it records the update for the
    post-update check), then stop any instance still running.
    No /T: when the updater started this installer, the installer is part
    of Prism's process tree, and /T killed the installer along with the app,
    so the update never installed. The onedir build has no child processes. }
  if WizardSilent then
    Sleep(3000);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM PrismDesktop.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(1500);
  Result := '';
end;
