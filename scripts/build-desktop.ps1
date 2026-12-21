[CmdletBinding()]
param([string] $OutputDirectory = 'dist')

$ErrorActionPreference = 'Stop'

function Invoke-DesktopBuildTool {
    param([string] $Tool, [string[]] $ToolArguments)
    & $Tool @ToolArguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Tool exited with code $LASTEXITCODE"
    }
}

if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or
    [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
    throw 'Build this package on Windows x64.'
}

$repositoryRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).ProviderPath
$buildRoot = Join-Path $repositoryRoot 'build\desktop'
$frontendStage = Join-Path $buildRoot ('vite-' + [Guid]::NewGuid().ToString('N'))
$oldProjectEnvironment = $env:UV_PROJECT_ENVIRONMENT
$oldPyInstallerConfig = $env:PYINSTALLER_CONFIG_DIR

Push-Location -LiteralPath $repositoryRoot
try {
    New-Item -ItemType Directory -Path $frontendStage -Force | Out-Null
    $env:UV_PROJECT_ENVIRONMENT = Join-Path $buildRoot '.venv'
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $buildRoot 'pyinstaller-cache'
    Invoke-DesktopBuildTool 'uv' @('sync', '--locked', '--no-dev', '--group', 'desktop')

    $frontendOutputs = Join-Path $buildRoot 'frontend-dist'
    $frontendInputs = 'index.html', 'package.json', 'package-lock.json', 'tsconfig.json',
        'vite.config.ts', 'src', 'public'
    foreach ($entry in $frontendInputs) {
        Copy-Item -LiteralPath (Join-Path 'frontend' $entry) -Destination $frontendStage -Recurse
    }
    Invoke-DesktopBuildTool 'npm.cmd' @('--prefix', $frontendStage, 'ci', '--no-audit', '--no-fund')
    Invoke-DesktopBuildTool 'npm.cmd' @(
        '--prefix', $frontendStage, 'run', 'build', '--', '--mode', 'desktop',
        '--outDir', $frontendOutputs, '--emptyOutDir'
    )

    $desktopPython = Join-Path $env:UV_PROJECT_ENVIRONMENT 'Scripts\python.exe'
    Invoke-DesktopBuildTool $desktopPython @(
        '-m', 'PyInstaller', '--noconfirm',
        '--workpath', (Join-Path $buildRoot 'pyinstaller'),
        '--distpath', $OutputDirectory,
        'packaging\music-desktop.spec'
    )
    Get-Item -LiteralPath (Join-Path $OutputDirectory '听见音乐.exe')
}
finally {
    $env:UV_PROJECT_ENVIRONMENT = $oldProjectEnvironment
    $env:PYINSTALLER_CONFIG_DIR = $oldPyInstallerConfig
    Pop-Location
    if (Test-Path -LiteralPath $frontendStage) {
        $resolvedStage = (Resolve-Path -LiteralPath $frontendStage).ProviderPath
        $resolvedBuildRoot = (Resolve-Path -LiteralPath $buildRoot).ProviderPath
        if ([IO.Path]::GetDirectoryName($resolvedStage) -eq $resolvedBuildRoot -and
            [IO.Path]::GetFileName($resolvedStage) -match '^vite-[0-9a-f]{32}$') {
            Remove-Item -LiteralPath $resolvedStage -Recurse -Force
        }
    }
}
