; Inno Setup 6.5+. SourceDir is the root of a single PyInstaller onedir build.
#if Product == "tasks"
  #define AppName "AI Work Tasks"
  #define Slug "AI-Work-Tasks"
#elif Product == "manage"
  #define AppName "AI Work Manage"
  #define Slug "AI-Work-Manage"
#else
  #error Product must be tasks or manage
#endif
#define BundleId "com.aiwork." + Product
#define Releases "https://github.com/yangshd66/AI-Work-Tasks/releases/latest"

[Setup]
AppId={#BundleId}
AppMutex={#BundleId}
AppName={#AppName}
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
AppUpdatesURL={#Releases}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; Keep the program separate from %LOCALAPPDATA%\AI Work Tasks and AI Work Manage.
DefaultDirName={localappdata}\Programs\{#AppName}
DisableDirPage=yes
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#AppName}.exe
SetupIconFile=..\app.ico
OutputDir=..\dist
OutputBaseFilename={#Slug}-Windows-x64-Setup
WizardStyle=modern
SolidCompression=yes
CloseApplications=no

[Languages]
#if FileExists(AddBackslash(CompilerPath) + "Languages\ChineseSimplified.isl")
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#else
Name: "english"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\{#AppName}.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppName}.exe"
Name: "{group}\下载新版 {#AppName}"; Filename: "{#Releases}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppName}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppName}.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
function HasWebView2(Root: Integer): Boolean;
var
  Version: String;
  PackedVersion: Int64;
begin
  { Keep the minimum Chromium version in sync with desktop.launch.has_webview2. }
  Result := RegQueryStringValue(Root,
    'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
    'pv', Version) and StrToVersion(Version, PackedVersion) and
    (ComparePackedVersion(PackedVersion, PackVersionComponents(100, 0, 0, 0)) >= 0);
end;

function InitializeSetup(): Boolean;
var
  Previous: String;
  CurrentVersion, NewVersion: Int64;
  ErrorCode: Integer;
begin
  Result := False;
  if RegQueryStringValue(HKCU,
      'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#BundleId}_is1',
      'DisplayVersion', Previous) and StrToVersion(Previous, CurrentVersion) and
      StrToVersion('{#AppVersion}', NewVersion) and
      (ComparePackedVersion(CurrentVersion, NewVersion) > 0) then
  begin
    SuppressibleMsgBox('已安装更高版本的 {#AppName} ' + Previous + '，本次安装已取消。',
      mbError, MB_OK, IDOK);
    Exit;
  end;
  if not (HasWebView2(HKLM32) or HasWebView2(HKCU)) then
  begin
    if SuppressibleMsgBox('请先安装或更新 Microsoft Edge WebView2 Evergreen 运行时，再重新运行此安装包。'
        + #13#10 + '现在打开微软官方下载页吗？', mbConfirmation, MB_YESNO, IDNO) = IDYES then
      ShellExec('open', 'https://developer.microsoft.com/microsoft-edge/webview2/#download-section',
        '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode);
    Exit;
  end;
  Result := True;
end;
