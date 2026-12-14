; Kilopo - Inno Setup script (generated config comes from build\config.iss)
#include "build\config.iss"
#define AppName "Kilopo"
#define AppGuid "6B1F4C2E-9A3D-4F7B-8C55-2D0E7A91B3F4"

[Setup]
AppId={{{#AppGuid}}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Kilopo
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=Kilopo-Setup
SetupIconFile={#SourceDir}\assets\app.ico
UninstallDisplayIcon={app}\assets\app.ico
UninstallDisplayName={#AppName}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[InstallDelete]
; the app used to be called Video Downloader, then Klip: remove the old shortcuts
Type: files; Name: "{autoprograms}\Video Downloader.lnk"
Type: files; Name: "{autodesktop}\Video Downloader.lnk"
Type: files; Name: "{autoprograms}\Klip.lnk"
Type: files; Name: "{autodesktop}\Klip.lnk"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\app.ico"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\app.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app.py"""; WorkingDir: "{app}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[Registry]
; videodownloader:// lets the browser extension open the app when it is closed
Root: HKCU; Subkey: "Software\Classes\videodownloader"; ValueType: string; ValueName: ""; ValueData: "URL:Kilopo"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\videodownloader"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\videodownloader\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\assets\app.ico"
Root: HKCU; Subkey: "Software\Classes\videodownloader\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\python\pythonw.exe"" ""{app}\app.py"" --tray ""%1"""

[UninstallDelete]
; the app updates yt-dlp by itself, so remove everything inside the folder on uninstall
Type: filesandordirs; Name: "{app}"

[Code]
function GetUninstallString(): String;
var
  sKey, sValue: String;
begin
  sKey := ExpandConstant('Software\Microsoft\Windows\CurrentVersion\Uninstall\{#emit SetupSetting("AppId")}_is1');
  sValue := '';
  if not RegQueryStringValue(HKCU, sKey, 'UninstallString', sValue) then
    RegQueryStringValue(HKLM, sKey, 'UninstallString', sValue);
  Result := sValue;
end;

procedure RemoveOldVersion();
var
  S: String;
  Code: Integer;
begin
  S := RemoveQuotes(GetUninstallString());
  if (S <> '') and FileExists(S) then
    Exec(S, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
    RemoveOldVersion();
end;
