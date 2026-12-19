; Inno Setup 6/7 Installer Script for VoxCursor
#define MyAppName "VoxCursor"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "VoxCursor"
#define MyAppURL "https://aistudio.google.com/apikey"
#define MyAppExeName "VoxCursor.exe"

[Setup]
AppId={{8D7C4E12-4A91-4B8F-9C25-3F6E2A1B90D4}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=VoxCursor_Setup_{#MyAppVersion}
SetupIconFile=..\voxcursor.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} — Голосове диктування
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
AppMutex=Local\VoxCursorSingleInstanceMutex
CloseApplications=yes
InfoAfterFile=POST_INSTALL_UK.txt
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "ukrainian"; MessagesFile: "compiler:Languages\Ukrainian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
ukrainian.LaunchApp=Запустити {#MyAppName} зараз
english.LaunchApp=Launch {#MyAppName} now
ukrainian.OpenAIStudio=Відкрити Google AI Studio для отримання безкоштовного API-ключа
english.OpenAIStudio=Open Google AI Studio to create a free API key
ukrainian.AutoStartTask=Запускати {#MyAppName} автоматично разом із Windows
english.AutoStartTask=Start {#MyAppName} automatically with Windows
ukrainian.DesktopIconTask=Створити ярлик на Робочому столі
english.DesktopIconTask=Create a desktop shortcut

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIconTask}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "{cm:AutoStartTask}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\build\installer_stage\VoxCursor\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\THIRD_PARTY_NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#MyAppName}"; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent
Filename: "https://aistudio.google.com/apikey"; Description: "{cm:OpenAIStudio}"; Flags: shellexec nowait postinstall skipifsilent unchecked
