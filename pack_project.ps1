# Script PowerShell để đóng gói project trước khi deploy
# - Xoá thư mục ảo môi trường (venv) và cache
# - Tạo requirements.txt (dùng pip freeze nếu có môi trường)
# - Nén project thành zip

param(
    [string]$OutZip = "bj-bot-package.zip",
    [switch]$UsePipFreeze
)

# Xoá các thư mục tạm phổ biến
$toRemove = @('venv','__pycache__','.cache')
foreach ($name in $toRemove) {
    Get-ChildItem -Path . -Directory -Recurse -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq $name } | ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }
}

if ($UsePipFreeze) {
    Write-Host "Tạo requirements.txt bằng pip freeze..."
    pip freeze > requirements.txt
} else {
    Write-Host "Dùng requirements.txt hiện có (nếu tồn tại)." 
}

if (Test-Path $OutZip) { Remove-Item $OutZip -Force }

Write-Host "Nén project vào $OutZip ..."
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory((Get-Location).Path, (Resolve-Path $OutZip))

Write-Host "Hoàn tất. Tệp: $OutZip"
