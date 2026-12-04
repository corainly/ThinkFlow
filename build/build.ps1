# 本地一键打包（Windows）。CI 走 .github/workflows/build.yml，步骤基本一致。
#   build\build.ps1 -Arch amd64
param(
    [ValidateSet("amd64", "arm64", "386")]
    [string]$Arch = "amd64",
    [string]$Version = "1.0.0"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root

Write-Host "==> 1/4 Python 后端 (PyInstaller)" -ForegroundColor Cyan
python -m PyInstaller --clean --noconfirm --distpath build\dist-py --workpath build\build-py build\pyinstaller.spec
New-Item -ItemType Directory -Force build\sidecar | Out-Null
Copy-Item build\dist-py\thinkflow-server.exe build\sidecar\thinkflow-server.exe -Force

Write-Host "==> 2/4 Windows 资源（图标 + 版本信息）" -ForegroundColor Cyan
Push-Location build
go run github.com/tc-hib/go-winres@latest simply --arch $Arch --icon ../assets/icon.ico --manifest gui --product-name "ThinkFlow" --product-version $Version --file-version $Version --file-description "启思 ThinkFlow"

Write-Host "==> 3/4 编译桌面壳 GOARCH=$Arch" -ForegroundColor Cyan
$env:GOOS = "windows"; $env:GOARCH = $Arch; $env:CGO_ENABLED = "0"
go get github.com/wailsapp/wails/v3/pkg/application@latest
go build -trimpath -ldflags "-H windowsgui -s -w" -o ..\dist\ThinkFlow-$Arch.exe .
Copy-Item "..\dist\ThinkFlow-$Arch.exe" "..\dist\ThinkFlow.exe" -Force
Pop-Location

Write-Host "==> 4/4 安装包 (NSIS)" -ForegroundColor Cyan
if (Get-Command makensis -ErrorAction SilentlyContinue) {
    makensis "/DARCH=$Arch" "/DVERSION=$Version" "/DDIST=$root\dist" "/DASSETS=$root\assets" build\installer.nsi
} else {
    Write-Warning "没找到 makensis，跳过安装包"
}

Write-Host "完成：dist\ThinkFlow.exe" -ForegroundColor Green
