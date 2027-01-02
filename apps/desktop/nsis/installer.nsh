; Flux NSIS installer / uninstaller customizations.
;
; electron-builder includes this file while compiling both the installer and the
; uninstaller (the latter with BUILD_UNINSTALLER defined).  Keep the two paths
; clearly separated: installation hooks run in the installer, un.* pages and
; customUnInstall run in the uninstaller.
;
; Data policy: Flux stores user data in %USERPROFILE%\.flux (FLUX_DATA_DIR or
; ~/.flux, with Electron state under the "desktop" subdirectory).  Electron's
; default product-name directories %APPDATA%\Flux and %LOCALAPPDATA%\Flux may
; also hold leftover state.  The uninstaller only ever removes those three
; fixed paths, and only when the user explicitly ticks the box on the
; interactive welcome page.  Silent uninstalls and the silent uninstall
; performed by an upgrade never delete data.
;
; The installer only supports per-current-user installation.  Data deletion is
; additionally gated on the uninstaller running as that same per-user mode and
; not inside a UAC elevation helper instance, so $PROFILE / $APPDATA /
; $LOCALAPPDATA always point at the current user's own directories.

!include "LogicLib.nsh"
!include "nsDialogs.nsh"
!include "UAC.nsh"
!include "getProcessInfo.nsh"
; ${GetParameters} / ${GetOptions}（preInit 用来识别 /allusers）。
; multiUser.nsh 也会包含它，头文件自身有 include guard，重复包含无副作用。
!include "FileFunc.nsh"

; 安装器拒绝启动时的退出码。
!define FLUX_EXIT_ALLUSERS_ARG 3
!define FLUX_EXIT_LEGACY_ALLUSERS 4

; _CHECK_APP_RUNNING reads $pid.  electron-builder only declares it when no
; customCheckAppRunning macro is supplied, and we reuse the built-in check.
Var pid

; zh-CN (LCID 2052) messages.  The installer build is configured with
; installerLanguages: [zh_CN], so 2052 is always loaded.
LangString fluxBackendClosing 2052 "正在关闭 Flux 本地服务（flux-backend.exe）..."

; Full path of the backend bundled by extraResources.  main.ts starts it from
; join(process.resourcesPath, "backend", "flux-backend.exe").
!define FLUX_BACKEND_EXE "$INSTDIR\resources\backend\flux-backend.exe"

; Fixed, test-friendly form of the only recursive delete used by the
; uninstaller.  Windows `rmdir /s` deletes directory junctions and directory
; symlinks as links only and never descends into their targets.
!define FLUX_RMDIR_CMD `"$SYSDIR\cmd.exe" /C rmdir /s /q`

!ifdef BUILD_UNINSTALLER
  Var DeleteFluxData
  Var DeleteFluxDataCheckbox
  Var DeleteFluxDataPage
!endif

; ---------------------------------------------------------------------------
; Installation: Start menu entry for the uninstaller
; ---------------------------------------------------------------------------
!macro customInstall
  CreateShortCut "$SMPROGRAMS\卸载 Flux.lnk" "$INSTDIR\${UNINSTALL_FILENAME}" "" "$INSTDIR\${APP_EXECUTABLE_FILENAME}" 0
!macroend

; ---------------------------------------------------------------------------
; Installation mode: current user only.
;
; multiUserUi.nsh calls this macro from its install-mode page (both installer
; and uninstaller).  Forcing $isForceCurrentInstall skips the page entirely, so
; no "install for all users" option is ever offered.
; ---------------------------------------------------------------------------
!macro customInstallMode
  StrCpy $isForceCurrentInstall "1"
!macroend

; ---------------------------------------------------------------------------
; Installation mode: refuse anything that would install for all users.
;
; `customInstallMode` only removes the UI option; a silent install can still be
; started with /allusers, and an older per-machine (all users) installation may
; still be registered under HKLM.  Neither is supported: installing the current
; user version on top of an all-users install would leave two installations
; pointing at the same GUID and make uninstall/reinstall ambiguous.
;
; preInit runs in .onInit before initMultiUser (and before electron-builder
; would elevate for a per-machine install), so refusing here means no files are
; touched.  It must not run in the BUILD_UNINSTALLER pass: .onInit is expanded
; there as well, only to write the uninstaller, and the uninstaller must keep
; working for existing installs.
; ---------------------------------------------------------------------------
!ifndef BUILD_UNINSTALLER
!macro preInit
  ; Make HKLM reads use the right registry view (32/64-bit).  The macro is
  ; idempotent, and running it early is harmless.
  !insertmacro check64BitAndSetRegView

  ${GetParameters} $R0
  ${GetOptions} $R0 "/allusers" $R1
  ${ifNot} ${Errors}
    ${if} ${Silent}
      SetErrorLevel ${FLUX_EXIT_ALLUSERS_ARG}
      Quit
    ${else}
      MessageBox MB_OK|MB_ICONSTOP "Flux 只支持为当前用户安装，不支持 /allusers。请去掉 /allusers 参数后重试。"
      SetErrorLevel ${FLUX_EXIT_ALLUSERS_ARG}
      Quit
    ${endif}
  ${endif}

  ; HKLM record = a legacy per-machine (all users) installation.  HKCU is the
  ; supported current-user installation and is handled by the normal upgrade
  ; path, so only HKLM is checked here.
  ReadRegStr $R2 HKLM "${INSTALL_REGISTRY_KEY}" InstallLocation
  ${if} $R2 != ""
    ${if} ${Silent}
      SetErrorLevel ${FLUX_EXIT_LEGACY_ALLUSERS}
      Quit
    ${else}
      MessageBox MB_OK|MB_ICONSTOP "检测到旧的所有用户安装，请先在 设置→应用 中卸载。"
      SetErrorLevel ${FLUX_EXIT_LEGACY_ALLUSERS}
      Quit
    ${endif}
  ${endif}
!macroend
!endif

; ---------------------------------------------------------------------------
; Stop the bundled backend before any files are touched.
;
; Flux.exe is handled by _CHECK_APP_RUNNING below.  flux-backend.exe is spawned
; separately by Electron and is not part of that check, so it needs its own
; graceful close followed by a forced stop.  Only processes whose
; ExecutablePath starts with this installation directory are touched; killing
; by image name would also hit a backend from another install or another user.
; ---------------------------------------------------------------------------
; Register use for the backend-stop loop.  Keep these disjoint: the retry
; counter in $R1 must survive every call to fluxFindBackendPid, otherwise the
; loop can never reach its limit and spins forever.
;   $R0 = PID of this installation's flux-backend.exe ("" when not running)
;   $R1 = forced-stop retry counter (owned by fluxStopBackend)
;   $R2 = return value of taskkill / Stop-Process (discarded)
;   $R3 = return value of nsExec::ExecToStack (must be 0; non-zero clears $R0)
;   $0..$2 = scratch registers (SetEnvironmentVariableW / PID digit validation)
; $INSTDIR can contain characters that would terminate the PowerShell string
; (quotes) or be expanded by PowerShell ($).  Never interpolate it into the
; command text: pass it through the process environment and let PowerShell read
; $env:FLUX_INSTDIR.  The value is used as a plain prefix, not re-parsed.
!macro fluxFindBackendPid
  ; $0..$2 are safe here: the backend-stop loop only preserves $R1 across calls.
  System::Call 'kernel32::SetEnvironmentVariableW(w "FLUX_INSTDIR", w "$INSTDIR")i .r0'
  nsExec::ExecToStack `"$PowerShellPath" -NoProfile -NonInteractive -Command "$$d = $$env:FLUX_INSTDIR.TrimEnd('\') + '\'; $$p = Get-CimInstance Win32_Process -Filter \"Name='flux-backend.exe'\" | Where-Object { $$_.ExecutablePath -and $$_.ExecutablePath.StartsWith($$d, [System.StringComparison]::OrdinalIgnoreCase) } | Select-Object -First 1 -ExpandProperty ProcessId; if ($$p) { [Console]::Out.Write([string]$$p) }"`
  Pop $R3  ; nsExec return value; must be 0 or stdout may contain error text
  Pop $R0  ; PID text, empty when this installation has no running backend
  ${if} $R3 != 0
    StrCpy $R0 ""
  ${else}
    ; Validate $R0 is strictly non-empty ASCII digits before passing it to
    ; taskkill / Stop-Process (never interpolate error text).
    StrLen $1 $R0
    ${if} $1 == 0
      StrCpy $R0 ""
    ${else}
      StrCpy $0 0
      ${while} $0 < $1
        StrCpy $2 $R0 1 $0
        ${if} $2 != "0"
        ${andIf} $2 != "1"
        ${andIf} $2 != "2"
        ${andIf} $2 != "3"
        ${andIf} $2 != "4"
        ${andIf} $2 != "5"
        ${andIf} $2 != "6"
        ${andIf} $2 != "7"
        ${andIf} $2 != "8"
        ${andIf} $2 != "9"
          StrCpy $R0 ""
          ${break}
        ${endif}
        IntOp $0 $0 + 1
      ${endwhile}
      ${if} $R0 != ""
        IntOp $0 $R0 + 0
        ${if} $0 <= 0
          StrCpy $R0 ""
        ${endif}
      ${endif}
    ${endif}
  ${endif}
!macroend

!macro fluxStopBackend
  ${if} $IsPowerShellAvailable == 0
    StrCpy $R1 0
    flux_backend_loop:
      !insertmacro fluxFindBackendPid
      ${if} $R0 == ""
        Goto flux_backend_done
      ${endif}

      DetailPrint "$(fluxBackendClosing)"
      ; Graceful attempt first: taskkill without /F, addressed by PID.
      nsExec::Exec `"$SYSDIR\cmd.exe" /C taskkill /PID $R0 >NUL 2>NUL`
      Pop $R2
      Sleep 1500

      !insertmacro fluxFindBackendPid
      ${if} $R0 == ""
        Goto flux_backend_done
      ${endif}

      IntOp $R1 $R1 + 1
      ${if} $R1 > 3
        MessageBox MB_OK|MB_ICONSTOP "无法结束 Flux 本地服务：${FLUX_BACKEND_EXE} 仍在运行（可能权限不足或进程无响应）。请在任务管理器中结束该路径的 flux-backend.exe 后重试。" /SD IDOK
        SetErrorLevel 2
        Quit
      ${endif}

      DetailPrint "强制结束本安装目录的 flux-backend.exe（第 $R1 次）..."
      nsExec::Exec `"$PowerShellPath" -NoProfile -NonInteractive -Command "Stop-Process -Id $R0 -Force -ErrorAction SilentlyContinue"`
      Pop $R2
      Sleep 1000
      Goto flux_backend_loop

    flux_backend_done:
  ${else}
    ; No PowerShell: there is no safe way to identify the process by its
    ; executable path, and killing by image name is forbidden.  Use a write-open
    ; on the bundled exe to detect whether this installation's backend is still
    ; running; a running image cannot be opened for append.
    ${if} ${FileExists} "${FLUX_BACKEND_EXE}"
      ClearErrors
      FileOpen $R0 "${FLUX_BACKEND_EXE}" a
      ${if} ${Errors}
        MessageBox MB_OK|MB_ICONSTOP "无法自动结束 Flux 本地服务：${FLUX_BACKEND_EXE} 仍在运行（未找到 PowerShell，无法按安装目录安全结束进程）。请在任务管理器中结束该路径的 flux-backend.exe 后重试。" /SD IDOK
        SetErrorLevel 2
        Quit
      ${endif}
      FileClose $R0
    ${endif}
  ${endif}
!macroend

; Defining customCheckAppRunning replaces electron-builder's default check, so
; call the built-in one for Flux.exe and then cover the bundled backend.
!macro customCheckAppRunning
  !insertmacro IS_POWERSHELL_AVAILABLE
  !insertmacro _CHECK_APP_RUNNING
  !insertmacro fluxStopBackend
!macroend

; ---------------------------------------------------------------------------
; Uninstaller: interactive welcome page with an opt-in data deletion checkbox
; ---------------------------------------------------------------------------
!macro customUnWelcomePage
  Function un.FluxDeleteDataPageCreate
    ; Silent uninstall (/S) and the silent uninstall run by an upgrade must not
    ; show this page or delete data.
    ${if} ${Silent}
    ${orIf} ${isUpdated}
      StrCpy $DeleteFluxData "0"
      Abort
    ${endif}

    StrCpy $DeleteFluxData "0"
    StrCpy $DeleteFluxDataCheckbox ""

    !insertmacro MUI_HEADER_TEXT "卸载 Flux" "选择卸载选项"
    nsDialogs::Create 1018
    Pop $DeleteFluxDataPage
    ${if} $DeleteFluxDataPage == error
      Abort
    ${endif}

    ${NSD_CreateLabel} 0u 0u 300u 24u "卸载会删除 Flux 程序文件、桌面快捷方式和开始菜单项。"
    Pop $0

    ; Deleting %USERPROFILE%\.flux is only safe when the uninstaller itself is
    ; running as the per-user installation and not inside the UAC inner
    ; (elevated) instance.  Otherwise only offer to keep the data.
    ${if} $installMode == "CurrentUser"
    ${andIfNot} ${UAC_IsInnerInstance}
      ${NSD_CreateCheckbox} 0u 34u 300u 12u "同时删除 Flux 本地数据"
      Pop $DeleteFluxDataCheckbox
      ${NSD_SetState} $DeleteFluxDataCheckbox ${BST_UNCHECKED}

      ${NSD_CreateLabel} 0u 58u 300u 52u "默认保留本地数据。勾选后将删除 %USERPROFILE%\.flux、%APPDATA%\Flux 和 %LOCALAPPDATA%\Flux。不会删除 .claude、.codex 或其他项目的文件。如果曾设置 FLUX_DATA_DIR，请自行删除对应目录。"
      Pop $0
    ${else}
      ${NSD_CreateLabel} 0u 34u 300u 76u "当前不是「为当前用户安装」，或以提权实例运行，无法安全确定本地数据目录。本次卸载将保留本地数据。"
      Pop $0
    ${endif}

    nsDialogs::Show
  FunctionEnd

  Function un.FluxDeleteDataPageLeave
    ${if} $DeleteFluxDataCheckbox == ""
      StrCpy $DeleteFluxData "0"
      Return
    ${endif}

    ${NSD_GetState} $DeleteFluxDataCheckbox $0
    ${if} $0 == ${BST_CHECKED}
      StrCpy $DeleteFluxData "1"
    ${else}
      StrCpy $DeleteFluxData "0"
    ${endif}
  FunctionEnd

  UninstPage custom un.FluxDeleteDataPageCreate un.FluxDeleteDataPageLeave
!macroend

; The page is skipped entirely for silent / upgrade uninstalls; keep the
; "do not delete" default in that case too.
!macro customUnInit
  StrCpy $DeleteFluxData "0"
!macroend

; ---------------------------------------------------------------------------
; Safe tree removal for user data directories (uninstaller only).
;
; Push the path, then `Call un.FluxSafeRemoveTree`.  The function:
;   1. returns immediately when the path does not exist;
;   2. if the path itself is a reparse point (junction / symlink), removes only
;      the link (RMDir without /r, or Delete for a file link);
;   3. otherwise uses `cmd /C rmdir /s /q`, which also removes nested
;      junctions / directory symlinks without descending into their targets.
;      The path is handed to cmd through FLUX_RMDIR_TARGET so literal `%...%`
;      sequences in a directory name are not expanded by cmd.
;
; Defined only for the uninstaller so the installer build does not carry an
; unreferenced un.* function.
; ---------------------------------------------------------------------------
!ifdef BUILD_UNINSTALLER
Function un.FluxSafeRemoveTree
  Exch $R9
  Push $R8
  Push $R7
  Push $0

  ; System plugin output registers are case-sensitive: `.R8` is $R8, while
  ; `.r8` would be the unrelated $8 and leave $R8 (read below) stale.
  System::Call 'kernel32::GetFileAttributesW(w "$R9")i .R8'
  ; INVALID_FILE_ATTRIBUTES (0xFFFFFFFF): nothing to delete.
  IntCmpU $R8 0xFFFFFFFF flux_safe_remove_done flux_safe_remove_exists flux_safe_remove_exists

  flux_safe_remove_exists:
  ; FILE_ATTRIBUTE_REPARSE_POINT (0x400): the path itself is a link.
  IntOp $R7 $R8 & 0x400
  ${if} $R7 != 0
    ; FILE_ATTRIBUTE_DIRECTORY (0x10): directory link, otherwise file link.
    IntOp $R7 $R8 & 0x10
    ${if} $R7 != 0
      RMDir "$R9"
    ${else}
      Delete "$R9"
    ${endif}
    Goto flux_safe_remove_done
  ${endif}

  ; cmd expands %VAR% even inside double quotes, so a directory literally named
  ; e.g. "a%TEMP%b" would be rewritten before rmdir sees it.  Pass the path via
  ; the environment and let cmd expand the variable once: the *value* is never
  ; re-expanded, so % sequences in the path stay literal.  (Escaping '%' on a
  ; cmd /C command line is unreliable; switching to the recursive NSIS RMDir
  ; form is not an option because it follows junctions/symlinks.)
  System::Call 'kernel32::SetEnvironmentVariableW(w "FLUX_RMDIR_TARGET", w "$R9")i .r0'
  nsExec::Exec '${FLUX_RMDIR_CMD} "%FLUX_RMDIR_TARGET%"'
  Pop $R7
  System::Call 'kernel32::SetEnvironmentVariableW(w "FLUX_RMDIR_TARGET", w "")i .r0'

  ; DirExists is not provided by every LogicLib version bundled with
  ; electron-builder, so detect a directory via the wildcard FileExists form.
  ${if} ${FileExists} "$R9\*.*"
  ${orIf} ${FileExists} "$R9"
    DetailPrint "部分 Flux 本地数据未能删除：$R9，请手动删除"
  ${endif}

  flux_safe_remove_done:
  Pop $0
  Pop $R7
  Pop $R8
  Pop $R9
FunctionEnd
!endif

!macro customUnInstall
  ; Remove the Start menu uninstall entry created at install time.  Desktop and
  ; Start menu application shortcuts are handled by electron-builder's default
  ; logic (including keeping them during upgrades).
  Delete "$SMPROGRAMS\卸载 Flux.lnk"

  ; Only the fixed default data directories, only when explicitly requested,
  ; never during a silent uninstall or the uninstall phase of an upgrade, and
  ; only for a per-current-user uninstall outside the UAC inner instance.
  ${if} $DeleteFluxData == "1"
    ${ifNot} ${isUpdated}
      ${ifNot} ${Silent}
        ${if} $installMode == "CurrentUser"
        ${andIfNot} ${UAC_IsInnerInstance}
          ; $PROFILE / $APPDATA / $LOCALAPPDATA are the current user's paths
          ; only in the current shell context.
          SetShellVarContext current

          ${if} $PROFILE != ""
            DetailPrint "正在删除 Flux 本地数据：$PROFILE\.flux"
            Push "$PROFILE\.flux"
            Call un.FluxSafeRemoveTree
          ${endif}
          ${if} $APPDATA != ""
            DetailPrint "正在删除 Flux 本地数据：$APPDATA\Flux"
            Push "$APPDATA\Flux"
            Call un.FluxSafeRemoveTree
          ${endif}
          ${if} $LOCALAPPDATA != ""
            DetailPrint "正在删除 Flux 本地数据：$LOCALAPPDATA\Flux"
            Push "$LOCALAPPDATA\Flux"
            Call un.FluxSafeRemoveTree
          ${endif}

          ; This installation mode should never be "all"; keep the context
          ; symmetric in case a future build enables it.
          ${if} $installMode == "all"
            SetShellVarContext all
          ${endif}
        ${else}
          DetailPrint "非当前用户安装或以提权实例运行，跳过删除本地数据"
        ${endif}
      ${endif}
    ${endif}
  ${endif}
!macroend
