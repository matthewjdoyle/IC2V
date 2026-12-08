param(
    [string] $FfmpegBundle,
    [string] $OutputDirectory,
    [string] $Version = $env:IC2V_VERSION,
    [string] $SigningThumbprint,
    [switch] $RequireSigning
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    $python = "python"
}

function Invoke-Checked([string] $Executable, [string[]] $Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Executable exited with code $LASTEXITCODE."
    }
}

function Sign-Executable([string] $Path) {
    if ($signTool) {
        Invoke-Checked $signTool (@("sign", "/fd", "SHA256", "/tr", "http://timestamp.digicert.com",
            "/td", "SHA256") + $signerArgs + @($Path))
        Invoke-Checked $signTool @("verify", "/pa", "/tw", $Path)
    }
}

$previousFfmpeg = $env:IMAGEIO_FFMPEG_EXE
$previousDist = $env:IC2V_DIST_PATH
$previousVersion = $env:IC2V_VERSION
$temporaryCertificate = $null
$signTool = $null
$buildLock = $null
$programFilesX86 = [Environment]::GetEnvironmentVariable("ProgramFiles(x86)")

Push-Location $projectRoot
try {
    if (-not $OutputDirectory) {
        $OutputDirectory = if ($FfmpegBundle) { "dist" } else { "dist\windows-local" }
    }
    $distPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
    $appPath = Join-Path $distPath "IC2V"
    $workPath = Join-Path $distPath "pyinstaller-work"
    $releaseFfmpeg = Join-Path $distPath "IC2V-ffmpeg-source.tar.gz"
    $releaseQt = Join-Path $distPath "IC2V-qt-source.zip"
    $releaseHeif = Join-Path $distPath "IC2V-heif-source.zip"
    $releaseChecksums = Join-Path $distPath "SHA256SUMS.txt"

    [IO.Directory]::CreateDirectory($distPath) | Out-Null
    $buildLock = [IO.FileStream]::new((Join-Path $distPath ".ic2v-build.lock"),
        [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None,
        4096, [IO.FileOptions]::DeleteOnClose)
    if (-not $FfmpegBundle -and (
        (Test-Path -LiteralPath $releaseFfmpeg) -or (Test-Path -LiteralPath $releaseQt) -or
        (Test-Path -LiteralPath $releaseChecksums))) {
        throw "Release assets already exist in '$distPath'. Choose a separate -OutputDirectory for local builds."
    }

    $iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
    if (-not $iscc) {
        $iscc = @(
            (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
            (Join-Path $programFilesX86 "Inno Setup 6\ISCC.exe")
        ) | Where-Object { Test-Path -LiteralPath $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
    }
    if (-not $iscc) {
        throw "Inno Setup 6 is required. Install it or add ISCC.exe to PATH."
    }

    if ($RequireSigning -or $SigningThumbprint) {
        if (-not $FfmpegBundle) {
            throw "Signing a release requires the matching FFmpeg executable and source archive. Supply -FfmpegBundle."
        }
        if (-not $SigningThumbprint -and (-not $env:SIGNING_CERTIFICATE -or -not $env:SIGNING_PASSWORD)) {
            throw "Supply a code-signing certificate through the configured signing secrets or -SigningThumbprint."
        }
        $signTool = (Get-Command signtool.exe -ErrorAction SilentlyContinue).Source
        if (-not $signTool) {
            $sdkBin = Join-Path $programFilesX86 "Windows Kits\10\bin"
            $signTool = Get-ChildItem -LiteralPath $sdkBin -Directory -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending |
                ForEach-Object { Join-Path $_.FullName "x64\signtool.exe" } |
                Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        }
        if (-not $signTool) {
            throw "Windows SDK SignTool is required for signing."
        }

        if ($SigningThumbprint) {
            $signerArgs = @("/sha1", $SigningThumbprint)
        } else {
            $temporaryCertificate = Join-Path ([IO.Path]::GetTempPath()) "ic2v-signing-$([guid]::NewGuid()).pfx"
            [IO.File]::WriteAllBytes($temporaryCertificate, [Convert]::FromBase64String($env:SIGNING_CERTIFICATE))
            $signerArgs = @("/f", $temporaryCertificate, "/p", $env:SIGNING_PASSWORD)
        }
    }

    if (-not $Version) {
        $Version = Invoke-Checked $python @("-c", "from ic2v import __version__; print(__version__)")
    }
    if ($Version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+[0-9A-Za-z.+-]*$') {
        throw "Invalid IC2V version: $Version"
    }
    $env:IC2V_VERSION = $Version
    $env:IC2V_DIST_PATH = $distPath

    if ($FfmpegBundle) {
        $FfmpegBundle = (Resolve-Path -LiteralPath $FfmpegBundle).Path
        $sourceArchive = Join-Path $FfmpegBundle "IC2V-ffmpeg-source.tar.gz"
        $checksum = Invoke-Checked "tar.exe" @("-xOf", $sourceArchive, "./ffmpeg.exe.sha256")
        if ($checksum -notmatch '^([a-fA-F0-9]{64})\s+ffmpeg\.exe$') {
            throw "The FFmpeg source archive is missing the matching executable checksum."
        }
        $expectedHash = $Matches[1]
        $env:IMAGEIO_FFMPEG_EXE = Join-Path $FfmpegBundle "ffmpeg.exe"
        if ((Get-FileHash -LiteralPath $env:IMAGEIO_FFMPEG_EXE -Algorithm SHA256).Hash -ne $expectedHash) {
            throw "The supplied FFmpeg executable does not match its source archive."
        }
    }

    if (Test-Path -LiteralPath $appPath) {
        $previousApp = Get-Item -LiteralPath $appPath -Force
        $expectedAppPath = Join-Path (Resolve-Path -LiteralPath $distPath).ProviderPath "IC2V"
        if ($previousApp.FullName -ne $expectedAppPath -or
            ($previousApp.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            -not (Test-Path -LiteralPath (Join-Path $appPath "IC2V.exe") -PathType Leaf)) {
            throw "'$appPath' is not an IC2V build directory. Choose a different -OutputDirectory."
        }
        # PyInstaller's cleanup can fail on read-only Windows directories.
        Remove-Item -LiteralPath $previousApp.FullName -Recurse -Force
    }

    Invoke-Checked $python @((Join-Path $PSScriptRoot "build-heif.py"), "--install")
    Invoke-Checked $python @("-m", "PyInstaller", "--noconfirm", "--distpath", $distPath,
        "--workpath", $workPath, (Join-Path $PSScriptRoot "ic2v-gui.spec"))
    $buildInfo = Join-Path $appPath "BUILD_INFO.txt"
    Invoke-Checked $python @("--version") | Set-Content -LiteralPath $buildInfo
    Invoke-Checked $python @("-m", "pip", "list", "--format=freeze") |
        Add-Content -LiteralPath $buildInfo
    Invoke-Checked $python @((Join-Path $PSScriptRoot "stage-heif-notices.py"), $appPath)
    Copy-Item -LiteralPath (Join-Path $projectRoot "build\heif\IC2V-heif-source.zip") -Destination $releaseHeif -Force
    if ($FfmpegBundle) {
        $packagedFfmpeg = Join-Path $appPath "_internal\ffmpeg.exe"
        if ((Get-FileHash -LiteralPath $packagedFfmpeg -Algorithm SHA256).Hash -ne $expectedHash) {
            throw "The packaged FFmpeg executable does not match its source archive."
        }
        $stagedQt = Join-Path $workPath "IC2V-qt-source.zip"
        Invoke-Checked $python @((Join-Path $PSScriptRoot "stage-windows-notices.py"),
            $appPath, $Version, $FfmpegBundle, $stagedQt)
    } else {
        @(
            "# Third-party notices"
            ""
            "This local build uses an FFmpeg executable selected by imageio-ffmpeg."
            "See https://ffmpeg.org/legal.html and https://www.qt.io/qt-licensing."
            "See HEIF-NOTICES.md for the bundled decoder and its matching sources."
        ) | Set-Content -LiteralPath (Join-Path $appPath "THIRD_PARTY_NOTICES.md")
    }

    Sign-Executable (Join-Path $appPath "IC2V.exe")
    if ($FfmpegBundle -and (Test-Path -LiteralPath $releaseChecksums -PathType Leaf)) {
        # The old manifest stops being valid when the installer is overwritten.
        Remove-Item -LiteralPath $releaseChecksums -Force
    }
    Invoke-Checked $iscc @((Join-Path $PSScriptRoot "windows-installer.iss"))
    $installer = Join-Path $distPath "IC2V-windows-x64-setup.exe"
    Sign-Executable $installer

    if ($FfmpegBundle) {
        if ($sourceArchive -ne $releaseFfmpeg) {
            Copy-Item -LiteralPath $sourceArchive -Destination $releaseFfmpeg -Force
        }
        Move-Item -LiteralPath $stagedQt -Destination $releaseQt -Force
        $stagedChecksums = Join-Path $workPath "SHA256SUMS.txt"
        Get-FileHash -LiteralPath $installer, $releaseFfmpeg, $releaseQt, $releaseHeif -Algorithm SHA256 |
            ForEach-Object { "$($_.Hash.ToLowerInvariant())  $([IO.Path]::GetFileName($_.Path))" } |
            Set-Content -LiteralPath $stagedChecksums -Encoding ascii
        Move-Item -LiteralPath $stagedChecksums -Destination $releaseChecksums
    }
}
finally {
    if ($buildLock) {
        $buildLock.Dispose()
    }
    if ($temporaryCertificate) {
        Remove-Item -LiteralPath $temporaryCertificate -Force -ErrorAction SilentlyContinue
    }
    $env:IMAGEIO_FFMPEG_EXE = $previousFfmpeg
    $env:IC2V_DIST_PATH = $previousDist
    $env:IC2V_VERSION = $previousVersion
    Pop-Location
}
