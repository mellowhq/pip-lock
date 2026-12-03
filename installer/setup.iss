#define AppName "PiPLock"

[Setup]
AppId={{609A2507-7341-478A-BC55-05C8CD584E4D}
AppName=PiP固定
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\{#AppName}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
OutputDir=..\out
OutputBaseFilename=PiPLock-Setup
SetupIconFile=..\app\icon.ico
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
UninstallDisplayIcon={app}\PiPLock.exe

[Languages]
Name: "ja"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[Files]
Source: "..\dist\PiPLock\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\PiP固定"; Filename: "{app}\PiPLock.exe"
Name: "{autodesktop}\PiP固定"; Filename: "{app}\PiPLock.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PiPLock.exe"; Description: "{cm:LaunchProgram,PiP固定}"; Flags: nowait postinstall

[Code]
// アンインストールで自動起動の登録も消す
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'PiPLock');
end;
