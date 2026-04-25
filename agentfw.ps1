#Requires -Version 5.1
<#
.SYNOPSIS
  项目内启动器（PowerShell）。等价于: python -m agent_framework
  用法: .\agentfw.ps1 doctor
  说明: PowerShell 默认不会把“当前目录”加入 PATH，因此不要直接输入 agentfw，需加 .\ 前缀。
#>
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Error "python not found on PATH"
    exit 9009
}
python -m agent_framework @args
