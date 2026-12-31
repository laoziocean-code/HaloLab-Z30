# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0
# Copyright (c) 2026 HaloLab Z30 contributors
﻿param(
    [string]$Drive = "F:",
    [string]$PackDir = "d:\Z30刷机\wonder-lantern-z30\build\halolab_64_pack\Z30"
)
$ErrorActionPreference = "Stop"

$sdZ30 = Join-Path $Drive "Z30"
if (-not (Test-Path $Drive)) {
    throw "未检测到 SD 卡盘符 $Drive，请插入 Z30 SD 卡后重试。"
}
if (-not (Test-Path $PackDir)) {
    throw "未找到 64 相机卡包目录：$PackDir"
}

$ts = Get-Date -Format "yyyyMMdd-HHmmss"
$backupRoot = Join-Path "d:\Z30刷机\sd_backups" "Z30_backup_$ts"
New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null

Write-Host "[1/3] 备份原有 SD 卡配置与滤镜到 $backupRoot ..."
foreach ($rel in @("WL.PATCH", "WL.PAT", "WL-CAMS.CFG", "CAM_NAMES.TXT", "LUT", "NP3")) {
    $src = Join-Path $sdZ30 $rel
    if (Test-Path $src) {
        Copy-Item -Path $src -Destination $backupRoot -Recurse -Force
        Write-Host "  已备份: Z30\$rel"
    }
}

Write-Host "[2/3] 同步最新 WL.PATCH / WL-CAMS.CFG / CAM_NAMES.TXT ..."
New-Item -ItemType Directory -Force -Path $sdZ30 | Out-Null
foreach ($f in @("WL.PATCH", "WL-CAMS.CFG", "CAM_NAMES.TXT")) {
    Copy-Item -Path (Join-Path $PackDir $f) -Destination (Join-Path $sdZ30 $f) -Force
}
# 若卡上原本存在 FAT32 8.3 兼容文件 WL.PAT，同步写入相同字节
$patDst = Join-Path $sdZ30 "WL.PAT"
if (Test-Path $patDst) {
    Copy-Item -Path (Join-Path $PackDir "WL.PATCH") -Destination $patDst -Force
}

Write-Host "[3/3] 清理旧槽位并写入 32 云创 NP3 (B01..B32) + 32 胶片 LUT (LUT01..32) ..."
$sdNp3 = Join-Path $sdZ30 "NP3"
$sdLut = Join-Path $sdZ30 "LUT"
New-Item -ItemType Directory -Force -Path $sdNp3 | Out-Null
New-Item -ItemType Directory -Force -Path $sdLut | Out-Null
Get-ChildItem -Path $sdNp3 -Filter "*.YF4" -ErrorAction SilentlyContinue | Remove-Item -Force
Get-ChildItem -Path $sdLut -Filter "*.YF4" -ErrorAction SilentlyContinue | Remove-Item -Force
Copy-Item -Path (Join-Path $PackDir "NP3\*.YF4") -Destination $sdNp3 -Force
Copy-Item -Path (Join-Path $PackDir "LUT\*.YF4") -Destination $sdLut -Force

$np3Cnt = (Get-ChildItem -Path $sdNp3 -Filter "B*.YF4").Count
$lutCnt = (Get-ChildItem -Path $sdLut -Filter "LUT*.YF4").Count
Write-Host "[DONE] 同步完成！WL.PATCH + WL-CAMS.CFG + CAM_NAMES.TXT + NP3=$np3Cnt + LUT=$lutCnt（STA_WIFI.TXT/SHUTTER 等原有文件已完整保留）"
