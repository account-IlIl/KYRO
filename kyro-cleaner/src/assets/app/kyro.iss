; KYRO Cleaner installer (Inno Setup 6).
; Keep MyAppVersion in step with kyro_version.txt and VERSION in kyro_ui.py.
; Build the portable exe first (PyInstaller outputs dist\KYRO Cleaner.exe),
; then run build_installer.bat or compile this script with ISCC.

#define MyAppName "KYRO Cleaner"
#define MyAppVersion "1.1.0"
#define MyAppPublisher "Synth"
#define MyAppExeName "KYRO Cleaner.exe"

[Setup]
AppId={{7C3A9E21-4B6D-4F2A-9E85-1D0C5B7A3F42}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://discord.teamlaced.org/
AppSupportURL=https://discord.teamlaced.org/
DefaultDirName={autopf}\KYRO Cleaner
DefaultGroupName=KYRO Cleaner
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist\installer
OutputBaseFilename=KYRO-Setup-{#MyAppVersion}
SetupIconFile=kyro.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "kyro.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\KYRO Cleaner"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\kyro.ico"
Name: "{group}\Uninstall KYRO Cleaner"; Filename: "{uninstallexe}"
Name: "{autodesktop}\KYRO Cleaner"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\kyro.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,KYRO Cleaner}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ResultCode: Integer;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    { remove the logon task and the fallback Run value the app may have set }
    Exec(ExpandConstant('{sys}\schtasks.exe'), '/Delete /TN KYRO /F', '',
      SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExpandConstant('{sys}\reg.exe'),
      'delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v KYRO /f',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec(ExpandConstant('{sys}\reg.exe'),
      'delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v laced-cleaner /f',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
end;
