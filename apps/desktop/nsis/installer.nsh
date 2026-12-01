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

!include "LogicLib.nsh"
!include "nsDialogs.nsh"
!include "getProcessInfo.nsh"

; _CHECK_APP_RUNNING reads $pid.  electron-builder only declares it when no
; customCheckAppRunning macro is supplied, and we reuse the built-in check.
Var pid

; zh-CN (LCID 2052) messages for the bundled PyInstaller backend.  The installer
; build is configured with installerLanguages: [zh_CN], so 2052 is always loaded.
LangString fluxBackendClosing 2052 "正在关闭 Flux 本地服务（flux-backend.exe）..."
LangString fluxBackendCannotClose 2052 "无法关闭 Flux 本地服务（flux-backend.exe）。请手动结束该进程后重试卸载。"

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
; Stop the bundled backend before any files are touched.
;
; Flux.exe is handled by _CHECK_APP_RUNNING below.  flux-backend.exe is spawned
; separately by Electron and is not part of that check, so it needs its own
; graceful close followed by a forced taskkill.
; ---------------------------------------------------------------------------
!macro fluxStopBackend
  !insertmacro FIND_PROCESS "flux-backend.exe" $R0
  ${if} $R0 == 0
    DetailPrint "$(fluxBackendClosing)"
    ; Graceful attempt first (taskkill without /F).
    nsExec::Exec `"$SYSDIR\cmd.exe" /C taskkill /IM "flux-backend.exe" /FI "USERNAME eq %USERNAME%" >NUL 2>NUL`
    Pop $0
    Sleep 1500

    StrCpy $R1 0
    flux_backend_kill_loop:
      !insertmacro FIND_PROCESS "flux-backend.exe" $R0
      ${if} $R0 != 0
        Goto flux_backend_done
      ${endif}

      IntOp $R1 $R1 + 1
      ${if} $R1 > 3
        MessageBox MB_OK|MB_ICONSTOP "$(fluxBackendCannotClose)" /SD IDOK
        SetErrorLevel 2
        Quit
      ${endif}

      DetailPrint "强制结束 flux-backend.exe（第 $R1 次）..."
      nsExec::Exec `"$SYSDIR\cmd.exe" /C taskkill /F /IM "flux-backend.exe" /FI "USERNAME eq %USERNAME%" >NUL 2>NUL`
      Pop $0
      Sleep 1000
      Goto flux_backend_kill_loop

    flux_backend_done:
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

    !insertmacro MUI_HEADER_TEXT "卸载 Flux" "选择卸载选项"
    nsDialogs::Create 1018
    Pop $DeleteFluxDataPage
    ${if} $DeleteFluxDataPage == error
      Abort
    ${endif}

    ${NSD_CreateLabel} 0u 0u 300u 24u "卸载会删除 Flux 程序文件、桌面快捷方式和开始菜单项。"
    Pop $0

    ${NSD_CreateCheckbox} 0u 34u 300u 12u "同时删除 Flux 本地数据"
    Pop $DeleteFluxDataCheckbox
    ${NSD_SetState} $DeleteFluxDataCheckbox ${BST_UNCHECKED}

    ${NSD_CreateLabel} 0u 58u 300u 52u "默认保留本地数据。勾选后将删除 %USERPROFILE%\.flux、%APPDATA%\Flux 和 %LOCALAPPDATA%\Flux。不会删除 .claude、.codex 或其他项目的文件。如果曾设置 FLUX_DATA_DIR，请自行删除对应目录。"
    Pop $0

    nsDialogs::Show
  FunctionEnd

  Function un.FluxDeleteDataPageLeave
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

!macro customUnInstall
  ; Remove the Start menu uninstall entry created at install time.  Desktop and
  ; Start menu application shortcuts are handled by electron-builder's default
  ; logic (including keeping them during upgrades).
  Delete "$SMPROGRAMS\卸载 Flux.lnk"

  ; Only the fixed default data directories, only when explicitly requested,
  ; and never during a silent uninstall or the uninstall phase of an upgrade.
  ${if} $DeleteFluxData == "1"
    ${ifNot} ${isUpdated}
      ${ifNot} ${Silent}
        ${if} $PROFILE != ""
          DetailPrint "正在删除 Flux 本地数据：$PROFILE\.flux"
          RMDir /r "$PROFILE\.flux"
        ${endif}
        ${if} $APPDATA != ""
          DetailPrint "正在删除 Flux 本地数据：$APPDATA\Flux"
          RMDir /r "$APPDATA\Flux"
        ${endif}
        ${if} $LOCALAPPDATA != ""
          DetailPrint "正在删除 Flux 本地数据：$LOCALAPPDATA\Flux"
          RMDir /r "$LOCALAPPDATA\Flux"
        ${endif}
      ${endif}
    ${endif}
  ${endif}
!macroend
