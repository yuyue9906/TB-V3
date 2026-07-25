$ErrorActionPreference = "Stop"

Write-Host "1. Starting Optimized Build (Lite Version)..."
$python = "python"
$pipIndexUrl = "https://pypi.tuna.tsinghua.edu.cn/simple"
$pipTrustedHost = "pypi.tuna.tsinghua.edu.cn"
$playwrightDownloadHost = "https://npmmirror.com/mirrors/playwright"
$app_version = "TB_AutoV4.01"
if (Test-Path "config\config.example.yaml") {
    $cfg_raw = Get-Content "config\config.example.yaml" -Raw -Encoding UTF8
    if ($cfg_raw -match "(?m)^\s*version\s*:\s*(.+)$") {
        $app_version = $Matches[1].Trim()
    }
}
$app_name = ($app_version -replace "[^A-Za-z0-9._-]", "_")
if (!$app_name) {
    $app_name = "TB_AutoV4.01"
}

function Invoke-CheckedCommand {
    param(
        [Parameter(Mandatory = $true)]
        [scriptblock]$Command,
        [Parameter(Mandatory = $true)]
        [string]$ErrorMessage
    )

    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw $ErrorMessage
    }
}

function Test-PythonModule {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ModuleName
    )

    $previousErrorActionPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & $python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('$ModuleName') else 1)" *> $null
        return $LASTEXITCODE -eq 0
    } finally {
        $ErrorActionPreference = $previousErrorActionPreference
    }
}

Write-Host "0. Checking and installing Python build dependencies from mirror..."
Invoke-CheckedCommand `
    -Command { & $python -m pip install -i $pipIndexUrl --trusted-host $pipTrustedHost PyInstaller -r requirements.txt } `
    -ErrorMessage "Failed to install Python dependencies from mirror."

$pyinstaller_args = @(
    "--noconfirm",
    "--onedir",
    "--windowed",
    "--icon", "icon.ico",
    "--name", $app_name,
    "--exclude-module", "torch",
    "--exclude-module", "matplotlib",
    "--exclude-module", "pandas",
    "--exclude-module", "numba",
    "--exclude-module", "tkinter",
    "--exclude-module", "jedi",
    "--exclude-module", "IPython",
    "--exclude-module", "scipy",
    "--exclude-module", "PyQt5",
    "--exclude-module", "PyQt6",
    "--collect-submodules", "playwright",
    "--collect-data", "playwright",
    "--collect-submodules", "rapidocr_onnxruntime",
    "--collect-data", "rapidocr_onnxruntime",
    "--collect-submodules", "pypinyin",
    "--collect-data", "pypinyin",
    "--hidden-import", "fitz",
    "--hidden-import", "onnxruntime",
    "--hidden-import", "xlrd",
    "--hidden-import", "win32com",
    "--hidden-import", "win32com.client",
    "--hidden-import", "pythoncom",
    "--hidden-import", "pywintypes",
    "--hidden-import", "win32crypt",
    "--hidden-import", "PIL",
    "--hidden-import", "PIL.Image",
    "--hidden-import", "PIL.ImageGrab",
    "--add-data", "config\\config.example.yaml;config",
    "--clean",
    "main.py"
)

Invoke-CheckedCommand `
    -Command { & $python -m PyInstaller @pyinstaller_args } `
    -ErrorMessage "PyInstaller build failed."

$dist_path = "dist\$app_name"
$config_path = "$dist_path\config"
if (!(Test-Path $config_path)) {
    New-Item -ItemType Directory -Path $config_path | Out-Null
}
Copy-Item -Path "config\config.example.yaml" -Destination "$config_path\" -Force

$browsers_path = "$dist_path\_internal\playwright\driver\package\.local-browsers"
if (!(Test-Path $browsers_path)) {
    New-Item -ItemType Directory -Path $browsers_path | Out-Null
}

Write-Host "2. Installing Playwright Chromium into dist..."
$prev_browsers_path = $env:PLAYWRIGHT_BROWSERS_PATH
$prev_playwright_download_host = $env:PLAYWRIGHT_DOWNLOAD_HOST
try {
    $env:PLAYWRIGHT_BROWSERS_PATH = $browsers_path
    $env:PLAYWRIGHT_DOWNLOAD_HOST = $playwrightDownloadHost
    & $python -m playwright install chromium --no-shell
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Failed to install Playwright Chromium from mirror, retrying with official source..."
        Remove-Item Env:PLAYWRIGHT_DOWNLOAD_HOST -ErrorAction SilentlyContinue
        Invoke-CheckedCommand `
            -Command { & $python -m playwright install chromium --no-shell } `
            -ErrorMessage "Failed to install Playwright Chromium."
    }
} finally {
    $env:PLAYWRIGHT_BROWSERS_PATH = $prev_browsers_path
    $env:PLAYWRIGHT_DOWNLOAD_HOST = $prev_playwright_download_host
}

Write-Host "3. Cleaning Playwright redundant binaries..."
$browsers_path = "$dist_path\_internal\playwright\driver\package\.local-browsers"
if (Test-Path $browsers_path) {
    Get-ChildItem -Path $browsers_path -Filter "firefox-*" -Directory | ForEach-Object {
        Remove-Item -Path $_.FullName -Recurse -Force
    }
    Get-ChildItem -Path $browsers_path -Filter "webkit-*" -Directory | ForEach-Object {
        Remove-Item -Path $_.FullName -Recurse -Force
    }
    Get-ChildItem -Path $browsers_path -Filter "ffmpeg-*" -Directory | ForEach-Object {
        Remove-Item -Path $_.FullName -Recurse -Force
    }
    Get-ChildItem -Path $browsers_path -Filter "chromium_headless_shell-*" -Directory | ForEach-Object {
        Remove-Item -Path $_.FullName -Recurse -Force
    }
}

Write-Host "Build Complete! Check $dist_path."

Write-Host "4. Creating release zip package for one-click update..."
$zip_path = "dist\$app_name.zip"
if (Test-Path $zip_path) {
    Remove-Item -Path $zip_path -Force
}

# Older releases used their version (or the original product name) as the EXE
# name. Their updater searches the package for that exact current EXE name.
# Add temporary compatibility aliases only to the upgrade ZIP so those clients
# can enter V4. The colleague-facing release folder remains clean.
$compat_exe_names = @(
    "TB_Auto_Assistant_Lite.exe",
    "TBTool_V3.01-000.exe",
    "TBTool_V3.02-000.exe",
    "V4.00-000.exe"
)
$primary_exe = Join-Path $dist_path "$app_name.exe"
$compat_exe_paths = @()
try {
    foreach ($compat_exe_name in $compat_exe_names) {
        if ($compat_exe_name -ne "$app_name.exe") {
            $compat_exe_path = Join-Path $dist_path $compat_exe_name
            Copy-Item -LiteralPath $primary_exe -Destination $compat_exe_path -Force
            $compat_exe_paths += $compat_exe_path
        }
    }
    Compress-Archive -Path "$dist_path\*" -DestinationPath $zip_path -Force
} finally {
    foreach ($compat_exe_path in $compat_exe_paths) {
        if (Test-Path -LiteralPath $compat_exe_path) {
            Remove-Item -LiteralPath $compat_exe_path -Force
        }
    }
}
Write-Host "Release package created: $zip_path"
