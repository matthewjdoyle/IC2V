# Windows releases

GitHub Actions publishes a Windows x64 installer when a `v`-prefixed release
tag is pushed. It builds FFmpeg from pinned sources, runs the test suite
against that executable, and smoke-tests the installed app with a system-only
`PATH`. Running **Desktop builds** manually produces the same files as an
Actions artifact for testing.

| Release asset | Contents |
| --- | --- |
| `IC2V-windows-x64-setup.exe` | Windows x64 installer |
| `IC2V-ffmpeg-source.tar.gz` | Corresponding FFmpeg and library sources and build script |
| `IC2V-qt-source.zip` | Corresponding Qt modules, PySide6, and Shiboken sources |
| `SHA256SUMS.txt` | SHA-256 checksums for the installer and source archives |

## Publish an unsigned preview

Push a tag in the form `vMAJOR.MINOR.PATCH-preview.N` from the commit you want
to release. For example, use `v0.1.0-preview.1` for the first preview of
`v0.1.0`. The workflow publishes it as a GitHub prerelease labelled
**unsigned Windows preview**. The README links to the releases page, where
testers can find the prerelease and its assets.

## Publish a signed release

For a signing certificate that your provider supplies as a password-protected
PFX, add these [repository Actions secrets](https://github.com/matthewjdoyle/IC2V/settings/secrets/actions).

- `WINDOWS_SIGNING_CERTIFICATE` contains the Base64-encoded PFX.
- `WINDOWS_SIGNING_PASSWORD` contains its password.

Use a publicly trusted Authenticode signing certificate. The build verifies
the signatures and their timestamps before uploading the release assets.

Push a tag such as `v0.1.0` after the release changes are on the desired commit.
The workflow creates a draft, uploads all four assets, and publishes it as
the latest release.

## Build and sign locally

In Ubuntu or WSL, install `g++-mingw-w64-x86-64-win32`, `nasm`, `pkg-config`,
`make`, and `curl`. From the IC2V checkout, build the Windows FFmpeg bundle.

```bash
bash packaging/build-ffmpeg-windows.sh build/ffmpeg-windows
```

In Windows PowerShell, with Python 3.11 or later, Inno Setup 6, and the Windows
SDK installed, run the following. `-SigningThumbprint` selects a certificate
with an accessible private key in the current user's Windows certificate store.

```powershell
python -m pip install -e ".[desktop,build]"
.\packaging\build-windows.ps1 -FfmpegBundle build\ffmpeg-windows -SigningThumbprint YOUR_CERTIFICATE_THUMBPRINT
```

Omitting `-SigningThumbprint` produces an unsigned release candidate. With
`-FfmpegBundle`, the build downloads and verifies the source archives for
the Qt and PySide6 versions it packages. Keep the four release assets from
`dist` together. If you sign with a separate tool, update `SHA256SUMS.txt`
after signing the installer.

For a local-only build, run `build-windows.ps1` without `-FfmpegBundle`.
It writes to `dist/windows-local` by default. Use `-OutputDirectory` for a
different location. The local-only build rejects output directories that
already contain release source archives or a release checksum manifest.

The FFmpeg source archive contains the input archives, their checksums, and
the build script. To build from the supplied archives, extract it and run
`bash build-ffmpeg-windows.sh output` from the extracted directory.

The installed `THIRD_PARTY_NOTICES.md` records the Qt and PySide6 versions
and explains how to replace the libraries. [Third-party notices](THIRD_PARTY_NOTICES.md)
