; 启思 ThinkFlow 安装包（NSIS）
; CI 通过 -DARCH / -DVERSION 传参
Unicode true
!include "MUI2.nsh"

!ifndef ARCH
  !define ARCH "amd64"
!endif
!ifndef VERSION
  !define VERSION "0.0.0"
!endif

!define APPNAME "ThinkFlow"
!define APPNAME_CN "启思 ThinkFlow"
!define PUBLISHER "corainly"

; 产物目录与资源目录由调用方用 -DDIST / -DASSETS 传入绝对路径，
; 不传时按「当前目录的上一级」兜底（本地在 build/ 里跑 makensis 的情况）
!ifndef DIST
  !define DIST "..\dist"
!endif
!ifndef ASSETS
  !define ASSETS "..\assets"
!endif

; CI 产出 ThinkFlow-<arch>.exe，本地脚本产出 ThinkFlow.exe，两种都认
!if /FileExists "${DIST}\ThinkFlow-${ARCH}.exe"
  !define APPEXE "ThinkFlow-${ARCH}.exe"
!else
  !define APPEXE "ThinkFlow.exe"
!endif

Name "${APPNAME_CN}"
OutFile "${DIST}\ThinkFlow-${ARCH}-setup.exe"

!if "${ARCH}" == "386"
  InstallDir "$PROGRAMFILES\${APPNAME}"
!else
  InstallDir "$PROGRAMFILES64\${APPNAME}"
!endif
InstallDirRegKey HKLM "Software\${APPNAME}" "InstallDir"
RequestExecutionLevel admin
SetCompressor /SOLID lzma

!define MUI_ICON "${ASSETS}\icon.ico"
!define MUI_UNICON "${ASSETS}\icon.ico"
!define MUI_ABORTWARNING

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"
!insertmacro MUI_LANGUAGE "English"

Section "主程序" SecMain
  SetOutPath "$INSTDIR"
  File "${DIST}\${APPEXE}"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  CreateDirectory "$SMPROGRAMS\${APPNAME_CN}"
  CreateShortCut "$SMPROGRAMS\${APPNAME_CN}\${APPNAME_CN}.lnk" "$INSTDIR\ThinkFlow.exe" "" "$INSTDIR\ThinkFlow.exe" 0
  CreateShortCut "$DESKTOP\${APPNAME_CN}.lnk" "$INSTDIR\ThinkFlow.exe" "" "$INSTDIR\ThinkFlow.exe" 0
  WriteRegStr HKLM "Software\${APPNAME}" "InstallDir" "$INSTDIR"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayName" "${APPNAME_CN}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayIcon" "$INSTDIR\ThinkFlow.exe"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "UninstallString" "$INSTDIR\uninstall.exe"
  WriteRegDWORD HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "NoModify" 1
  WriteRegDWORD HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  Delete "$INSTDIR\ThinkFlow.exe"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\${APPNAME_CN}\${APPNAME_CN}.lnk"
  RMDir "$SMPROGRAMS\${APPNAME_CN}"
  Delete "$DESKTOP\${APPNAME_CN}.lnk"
  DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}"
  DeleteRegKey HKLM "Software\${APPNAME}"
SectionEnd
