; OrderShift NSIS 安装钩子（GD-2026-12-28-01 件3）：默认安装路径 D:\OrderShift（用户可在安装界面改）
!macro NSIS_HOOK_PREINIT
  StrCpy $INSTDIR "D:\OrderShift"
!macroend
