; Panecord installer for Inno Setup 6, built by packaging/build.py.
; Installs for the current user only (no admin prompt), into
; %LOCALAPPDATA%\Programs\Panecord.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{5E0B7C41-2F6A-4B8E-9A43-7C2D1F9E6B20}
AppName=Panecord
AppVersion={#AppVersion}
AppVerName=Panecord {#AppVersion}
AppPublisher=Niro54321
AppPublisherURL=https://github.com/Niro54321/Panecord
AppSupportURL=https://github.com/Niro54321/Panecord/issues
AppUpdatesURL=https://github.com/Niro54321/Panecord/releases
DefaultDirName={autopf}\Panecord
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=Panecord-Setup-{#AppVersion}
SetupIconFile=..\build\panecord.ico
UninstallDisplayIcon={app}\Panecord.exe
UninstallDisplayName=Panecord
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "startup"; Description: "Start Panecord when Windows starts (it waits in the tray)"
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "ffmpeg"; Description: "Download FFmpeg with winget, needed to record (about 100 MB)"; Check: NeedsFFmpeg

[Files]
Source: "..\dist\Panecord\*"; DestDir: "{app}"; Excludes: "panecord-selftest.exe"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Panecord"; Filename: "{app}\Panecord.exe"
Name: "{autodesktop}\Panecord"; Filename: "{app}\Panecord.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Panecord"; ValueData: """{app}\Panecord.exe"" --background"; Tasks: startup; Flags: uninsdeletevalue

[Run]
Filename: "winget.exe"; Parameters: "install --id Gyan.FFmpeg --exact --source winget --silent --accept-package-agreements --accept-source-agreements"; StatusMsg: "Downloading FFmpeg..."; Tasks: ffmpeg; Flags: runhidden waituntilterminated
Filename: "{app}\Panecord.exe"; Description: "Start Panecord now"; Flags: nowait postinstall skipifsilent
; Update in the Panecord window runs this quietly with /UPDATEDTO=<version>: open Panecord again afterwards
Filename: "{app}\Panecord.exe"; Parameters: "--updated {param:UPDATEDTO|}"; Flags: nowait runasoriginaluser; Check: RestartAfterUpdate

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM Panecord.exe /F"; Flags: runhidden; RunOnceId: "StopPanecord"

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

function RestartAfterUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATEDTO|}') <> '';
end;

function NeedsFFmpeg: Boolean;
begin
  Result := (FileSearch('ffmpeg.exe', GetEnv('PATH')) = '')
    and not FileExists(ExpandConstant('{localappdata}\Microsoft\WinGet\Links\ffmpeg.exe'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  { An older Panecord may be running from the tray; close it so its files can be replaced. }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM Panecord.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Value: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    { The settings window can also add this; remove it only if it points here. }
    if RegQueryStringValue(HKCU, RunKey, 'Panecord', Value) and
       (Pos(Lowercase(ExpandConstant('{app}')), Lowercase(Value)) > 0) then
      RegDeleteValue(HKCU, RunKey, 'Panecord');
  end;
end;
