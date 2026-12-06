$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $PSScriptRoot
& "$RootDir\setup.bat" @args
