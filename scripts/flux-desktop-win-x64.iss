; Flux 桌面端 Windows x64 安装包（Inno Setup 6）。
; 由 scripts/build_desktop_avalonia_win.ps1 通过环境变量传入路径与版本：
;   FLUX_IS_SOURCE  = dotnet publish + 便携运行时 + backend 的输出目录
;   FLUX_IS_OUTPUT  = 安装包输出目录
;   FLUX_IS_NAME    = 输出文件名（不含 .exe）
;   FLUX_APP_VERSION= 安装包版本号
; 没有 iscc 时脚本会跳过安装包，绿色压缩包仍会生成。
;
; 简体中文语言文件随仓库携带（scripts/inno-languages/ChineseSimplified.isl），
; 不依赖构建机 Inno Setup 安装目录是否带非官方语言包；文件缺失时回退英文。
; 可用 iscc /DMyMessagesFile=<路径> 显式指定其他语言文件。

#define MySourceDir GetEnv("FLUX_IS_SOURCE")
#define MyOutputDir GetEnv("FLUX_IS_OUTPUT")
#define MyOutputName GetEnv("FLUX_IS_NAME")
#define MyAppVersion GetEnv("FLUX_APP_VERSION")
; Windows 文件版本资源是四段数字：0.9.20 -> 0.9.20.0。
; 打包脚本已保证 MyAppVersion 是三段数字并拒绝 1.0.0 占位。
#define MyFileVersion (MyAppVersion + ".0")

#ifndef MyMessagesFile
  #define MyMessagesFile AddBackslash(SourcePath) + "inno-languages\ChineseSimplified.isl"
#endif

[Setup]
AppId={{8F3C1E7A-5B2D-4A91-9C6E-2D7B4F0A1C35}
AppName=Flux
AppVersion={#MyAppVersion}
VersionInfoVersion={#MyFileVersion}
VersionInfoProductVersion={#MyAppVersion}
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
; 图标由打包脚本复制到输出目录的 Assets/ 下。万一缺失就省略该指令，
; 改用 Inno Setup 默认图标，避免编译因缺文件中断。
#if FileExists(AddBackslash(MySourceDir) + "Assets\flux-app.ico")
SetupIconFile="{#MySourceDir}\Assets\flux-app.ico"
#endif

[Languages]
; 优先使用随仓库携带的简体中文语言包；万一缺失则回退英文默认语言，
; 保证安装包仍能编出来而不是直接失败。
#if FileExists(MyMessagesFile)
Name: "chinesesimplified"; MessagesFile: "{#MyMessagesFile}"
#else
Name: "english"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: unchecked

[Files]
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Flux"; Filename: "{app}\Flux.Desktop.exe"
Name: "{autodesktop}\Flux"; Filename: "{app}\Flux.Desktop.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Flux.Desktop.exe"; Description: "启动 Flux"; Flags: nowait postinstall skipifsilent
