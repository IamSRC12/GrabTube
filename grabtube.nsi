!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "WinMessages.nsh"
!include "LogicLib.nsh"

!ifndef APP_VERSION
!define APP_VERSION "1.0.0"
!endif

Name "GrabTube"
OutFile "GrabTube-Setup-${APP_VERSION}.exe"
InstallDir "$LOCALAPPDATA\GrabTube"
InstallDirRegKey HKCU "Software\GrabTube" "InstallDir"
RequestExecutionLevel user
ShowInstDetails show

!define MUI_ABORTWARNING
; !define MUI_ICON "assets\icon.ico"
; !define MUI_UNICON "assets\icon.ico"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_WELCOME
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "English"

Section "MainSection" SEC01
    SetOutPath "$INSTDIR"
    File /r "dist\GrabTube.exe"
    File /r "frontend\dist\*"
    CreateDirectory "$INSTDIR\backend\data"

    WriteRegStr HKCU "Software\GrabTube" "InstallDir" "$INSTDIR"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GrabTube" "DisplayName" "GrabTube"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GrabTube" "UninstallString" "$INSTDIR\Uninstall.exe"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GrabTube" "DisplayVersion" "${APP_VERSION}"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GrabTube" "Publisher" "GrabTube"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GrabTube" "DisplayIcon" "$INSTDIR\GrabTube.exe"

    CreateDirectory "$SMPROGRAMS\GrabTube"
    CreateShortCut "$SMPROGRAMS\GrabTube\GrabTube.lnk" "$INSTDIR\GrabTube.exe"
    CreateShortCut "$DESKTOP\GrabTube.lnk" "$INSTDIR\GrabTube.exe"

    WriteUninstaller "$INSTDIR\Uninstall.exe"
SectionEnd

Section -Post
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GrabTube" "InstallLocation" "$INSTDIR"
SectionEnd

Section "Uninstall"
    Delete "$INSTDIR\GrabTube.exe"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir /r "$INSTDIR"

    Delete "$SMPROGRAMS\GrabTube\GrabTube.lnk"
    RMDir "$SMPROGRAMS\GrabTube"
    Delete "$DESKTOP\GrabTube.lnk"

    DeleteRegKey HKCU "Software\GrabTube"
    DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GrabTube"
SectionEnd

Function .onInit
    ; Check if running and prompt to close
    FindWindow $0 "GrabTube"
    StrCmp $0 0 +3
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "GrabTube is running. Please close it first." IDRETRY +2
    Abort
FunctionEnd