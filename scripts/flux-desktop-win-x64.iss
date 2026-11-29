; Flux 桌面端 Windows x64 安装包（Inno Setup 6）。
; 由 scripts/build_desktop_avalonia_win.ps1 通过环境变量传入路径与版本：
;   FLUX_IS_SOURCE  = dotnet publish + 便携运行时 + backend 的输出目录
;   FLUX_IS_OUTPUT  = 安装包输出目录
;   FLUX_IS_NAME    = 输出文件名（不含 .exe）
;   FLUX_APP_VERSION= 安装包版本号
; 没有 iscc 时脚本会跳过安装包，绿色压缩包仍会生成。

#define MySourceDir GetEnv("FLUX_IS_SOURCE")
#define MyOutputDir GetEnv("FLUX_IS_OUTPUT")
#define MyOutputName GetEnv("FLUX_IS_NAME")
#define MyAppVersion GetEnv("FLUX_APP_VERSION")

[Setup]
AppId={{8F3C1E7A-5B2D-4A91-9C6E-2D7B4F0A1C35}
AppName=Flux
AppVersion={#MyAppVersion}
AppPublisher=Flux
AppPublisherURL=https://flux.qiuli55.top
DefaultDirName={localappdata}\Programs\Flux
DefaultGroupName=Flux
DisableProgramGroupPage=yes
OutputDir={#MyOutputDir}
OutputBaseFilename={#MyOutputName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
UninstallDisplayIcon={app}\Flux.Desktop.exe
SetupIconFile="{#MySourceDir}\Assets\flux-app.ico"

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: unchecked

[Files]
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Flux"; Filename: "{app}\Flux.Desktop.exe"
Name: "{autodesktop}\Flux"; Filename: "{app}\Flux.Desktop.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Flux.Desktop.exe"; Description: "启动 Flux"; Flags: nowait postinstall skipifsilent
