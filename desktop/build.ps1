# Builds V&V Lab Studio and its Windows installer from a repository checkout.
#
#   powershell -ExecutionPolicy Bypass -File desktop\build.ps1 -Release   # release build + NSIS installer, identifier org.vvlab.studio
#   powershell -ExecutionPolicy Bypass -File desktop\build.ps1 -Release -SideBySide   # the same, as "VV Lab Studio Preview", which installs next to VV Lab Studio
#   powershell -ExecutionPolicy Bypass -File desktop\build.ps1            # development build, no installer, identifier org.vvlab.devstudio
#   powershell -ExecutionPolicy Bypass -File desktop\build.ps1 -StageOnly # build and stage the domain hosts only
#
# Identity. tauri.conf.json carries the development identifier; only tauri.release.conf.json, applied
# by -Release, carries the identifier of the installed application, so a build made any other way can
# never share the installed profile (docs/incidents/2026-11-23-webview2-profile.md). The script checks
# the merged identifier before building and the identifier compiled into vv-studio.exe after.
#
# Build-time requirements: the Rust toolchain pinned in rust-toolchain.toml and Node.js (for the
# Tauri CLI in desktop/studio/node_modules). The first bundle downloads NSIS once. The installed
# application needs none of these.

param([switch]$StageOnly, [switch]$Release, [switch]$SideBySide)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$desktop = Join-Path $repo "desktop"
$stage = Join-Path $desktop "target\release\domains"

$DevIdentifier = "org.vvlab.devstudio"
$ReleaseIdentifier = "org.vvlab.studio"
$DevProductName = "VV Lab Studio (dev)"
$ReleaseProductName = "VV Lab Studio"
$studio = Join-Path $desktop "studio"
$baseConfig = Join-Path $studio "tauri.conf.json"
$releaseConfig = Join-Path $studio "tauri.release.conf.json"
$KnownIdentifiers = @($DevIdentifier, $ReleaseIdentifier, "org.vvlab.previewstudio")
$binary = "vv-studio"
if ($SideBySide) {
    # Its own name, program file, profile, modules and library: installing, running or removing it
    # leaves VV Lab Studio alone. The program file differs because the installer closes by file name.
    if (-not $Release) { throw "-SideBySide is an installer identity; use it with -Release" }
    $ReleaseIdentifier = "org.vvlab.previewstudio"
    $ReleaseProductName = "VV Lab Studio Preview"
    $releaseConfig = Join-Path $studio "tauri.sidebyside.conf.json"
    $binary = "vv-studio-preview"
}

function Step($text) { Write-Host "==> $text" }
function Get-ConfigValue($path, $name) {
    $json = Get-Content -Raw -Encoding UTF8 $path | ConvertFrom-Json
    return $json.$name
}
# Identifiers that appear, as UTF-8, in a compiled executable (Tauri compiles the identifier in).
# None of the known identifiers contains another, so they cannot match each other.
function Get-EmbeddedIdentifiers($exe) {
    $text = [System.Text.Encoding]::GetEncoding(28591).GetString([System.IO.File]::ReadAllBytes($exe))
    return @($KnownIdentifiers | Where-Object { $text.Contains($_) })
}
# A string as it appears in an executable: UTF-8 (compiled-in configuration) or UTF-16 (version resource).
function Test-Text($text, $value) {
    $latin = [System.Text.Encoding]::GetEncoding(28591) # what Get-ExeText reads the file as
    foreach ($encoding in @([System.Text.Encoding]::UTF8, [System.Text.Encoding]::Unicode)) {
        if ($text.Contains($latin.GetString($encoding.GetBytes($value)))) { return $true }
    }
    return $false
}
function Get-ExeText($exe) { return [System.Text.Encoding]::GetEncoding(28591).GetString([System.IO.File]::ReadAllBytes($exe)) }
$wanted = if ($Release) { $ReleaseIdentifier } else { $DevIdentifier }
$wantedProduct = if ($Release) { $ReleaseProductName } else { $DevProductName }
function Run($exe, [string[]]$arguments, $cwd) {
    Push-Location $cwd
    # Native tools write progress to stderr; only the exit code decides failure.
    $ErrorActionPreference = "Continue"
    $inherited = $env:CARGO_ENCODED_RUSTFLAGS
    try {
        if ($releaseFlags) { $env:CARGO_ENCODED_RUSTFLAGS = $releaseFlags }
        & $exe @arguments
        if ($LASTEXITCODE -ne 0) { throw "$exe $($arguments -join ' ') failed with exit code $LASTEXITCODE" }
    } finally { $env:CARGO_ENCODED_RUSTFLAGS = $inherited; Pop-Location }
}

# The identity of this build, checked before anything is compiled. -Release: the overlay must name
# the installed application exactly. Any other build: the merged identifier must not.
$mergedIdentifier = Get-ConfigValue $baseConfig "identifier"
if ($Release) {
    $overlayIdentifier = Get-ConfigValue $releaseConfig "identifier"
    if ($overlayIdentifier) { $mergedIdentifier = $overlayIdentifier }
}
$mergedProduct = Get-ConfigValue $baseConfig "productName"
if ($Release) {
    $overlayProduct = Get-ConfigValue $releaseConfig "productName"
    if ($overlayProduct) { $mergedProduct = $overlayProduct }
}
if ($mergedProduct -cne $wantedProduct) { throw "identity check failed: the merged Tauri productName is '$mergedProduct', expected '$wantedProduct'" }
if ($mergedIdentifier -cne $wanted) { throw "identity check failed: the merged Tauri identifier is '$mergedIdentifier', expected '$wanted'" }
# An inherited TAURI_CONFIG would merge on top of both files.
if ($env:TAURI_CONFIG) { throw "TAURI_CONFIG is set in this environment; unset it, the build identity comes from the two config files only" }
Step "Build identity: $mergedIdentifier ($(if ($Release) { 'release' } else { 'development' }))"

# A release may be handed to other people, so it must not carry the folders of this computer: panic
# messages and debug records would. These flags replace the ones in desktop/.cargo/config.toml, so
# that file's linker arguments are repeated here.
$private = [ordered]@{ ([Environment]::GetFolderPath("UserProfile")) = "home" }
if ($env:CARGO_HOME) { $private[$env:CARGO_HOME.TrimEnd("\", "/")] = "cargo" }
$private["$repo"] = "vv-lab"
$releaseFlags = ""
if ($Release) {
    $linker = @([regex]::Matches((Get-Content -Raw (Join-Path $desktop ".cargo\config.toml")), '"(link-arg=[^"]+)"') | ForEach-Object { "-C" + $_.Groups[1].Value })
    if (-not $linker) { throw "no linker arguments found in desktop/.cargo/config.toml" }
    $remap = @($private.Keys | ForEach-Object { "--remap-path-prefix=$_=$($private[$_])" })
    $releaseFlags = ($linker + @("-Clink-arg=/PDBALTPATH:%_PDB%") + $remap) -join [char]0x1f
}

Step "Ground-vehicle simulator (vv-lab, root package, bundled copy)"
# Built from desktop/ so desktop/.cargo/config.toml links the VC runtime statically, into its own
# target directory so the developer build in target/ is untouched. The sources are the same.
$vvlab = Join-Path $desktop "target\root-static\release\vv-lab.exe"
Run "cargo" @("build", "--release", "--bin", "vv-lab", "--manifest-path", (Join-Path $repo "Cargo.toml"), "--target-dir", (Join-Path $desktop "target\root-static")) $desktop

Step "Domain hosts (desktop workspace)"
Run "cargo" @("build", "--release", "-p", "vv-domain-rocket", "-p", "vv-domain-ascent", "-p", "vv-domain-ground", "-p", "vv-domain-reference") $desktop

Step "Staging domains into $stage"
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
$domains = @(
    @{ id = "rocket-landing"; crate = "domain-rocket"; exe = "vv-domain-rocket.exe"; extra = @() },
    @{ id = "launch-ascent"; crate = "domain-ascent"; exe = "vv-domain-ascent.exe"; extra = @() },
    @{ id = "ground-vehicle"; crate = "domain-ground"; exe = "vv-domain-ground.exe"; extra = @($vvlab) },
    @{ id = "reference-oscillator"; crate = "domain-reference"; exe = "vv-domain-reference.exe"; extra = @() }
)
foreach ($d in $domains) {
    $dir = Join-Path $stage $d.id
    New-Item -ItemType Directory -Force $dir | Out-Null
    Copy-Item (Join-Path $desktop "$($d.crate)\domain.json") $dir
    Copy-Item (Join-Path $desktop "target\release\$($d.exe)") $dir
    foreach ($f in $d.extra) { Copy-Item $f $dir }
}
Get-ChildItem -Recurse $stage | Where-Object { -not $_.PSIsContainer } | ForEach-Object {
    Write-Host ("    {0,-60} {1,10:N0} bytes" -f $_.FullName.Substring($stage.Length + 1), $_.Length)
}
Step "Investigation engine (vv-exec) and bundled claims (M13 Discovery Lab)"
# Built from desktop/ so desktop/.cargo/config.toml links the VC runtime statically, into its own
# target directory. Studio runs it as a child process; it never links it.
$execTarget = Join-Path $desktop "target\exec-static"
Run "cargo" @("build", "--release", "--locked", "--bin", "vv-exec", "--manifest-path", (Join-Path $repo "exec\Cargo.toml"), "--target-dir", $execTarget) $desktop
$engines = Join-Path (Join-Path $desktop "target") "release/engines"
$discovery = Join-Path (Join-Path $desktop "target") "release/discovery"
foreach ($d in @($engines, $discovery)) { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }
New-Item -ItemType Directory -Force $engines | Out-Null
Copy-Item (Join-Path (Join-Path $execTarget "release") "vv-exec.exe") $engines
# Claims name their base cases by relative path (../../cases/...), so the two folders keep the
# layout they have under exec/.
New-Item -ItemType Directory -Force $discovery | Out-Null
Copy-Item -Recurse (Join-Path $repo "exec\claims") (Join-Path $discovery "claims")
Copy-Item -Recurse (Join-Path $repo "exec\cases") (Join-Path $discovery "cases")
# M20: the recorded evidence package, read only, with the reconstruction when one was committed.
# Studio reads it through `vv-exec investigate-status`; the historical files are copied, never edited.
$evidence = Join-Path $discovery "evidence\g3-onset"
New-Item -ItemType Directory -Force (Join-Path $evidence "package") | Out-Null
Copy-Item -Recurse (Join-Path $repo "docs\evidence\m13\g3-onset\*") (Join-Path $evidence "package")
$recon = Join-Path $repo "docs\evidence\m20\g3-onset-reconstruction\artifacts"
if (Test-Path $recon) { Copy-Item -Recurse $recon (Join-Path $evidence "reconstruction") }
Get-ChildItem -Recurse $engines, $discovery | Where-Object { -not $_.PSIsContainer } | ForEach-Object {
    Write-Host ("    {0,-60} {1,10:N0} bytes" -f $_.FullName.Substring($desktop.Length + 1), $_.Length)
}
if ($StageOnly) { exit 0 }

if (-not (Test-Path (Join-Path $studio "node_modules\@tauri-apps\cli"))) {
    Run "npm" @("ci", "--no-audit", "--no-fund") $studio
}
# Called through node directly: the npm command shim breaks on paths that contain '&'.
$tauri = Join-Path $studio "node_modules\@tauri-apps\cli\tauri.js"
if ($Release) {
    Step "Tauri bundle (NSIS installer), release identity from tauri.release.conf.json"
    Run "node" @($tauri, "build", "--config", $releaseConfig) $studio
} else {
    Step "Tauri build, development identity, no installer"
    Run "node" @($tauri, "build", "--no-bundle") $studio
}
$studioExe = Join-Path $desktop "target\release\$binary.exe"
$embedded = @(Get-EmbeddedIdentifiers $studioExe)
Write-Host "    $binary.exe carries: $($embedded -join ', ')"
if ($embedded.Count -ne 1 -or $embedded[0] -cne $wanted) { throw "identity check failed: $binary.exe carries '$($embedded -join ', ')', expected only '$wanted'" }
$exeText = Get-ExeText $studioExe
$hasDevName = Test-Text $exeText $DevProductName
$hasReleaseName = Test-Text $exeText $ReleaseProductName
if ($Release -and ($hasDevName -or -not $hasReleaseName)) { throw "identity check failed: vv-studio.exe does not carry the release product name '$ReleaseProductName' alone" }
if (-not $Release -and -not $hasDevName) { throw "identity check failed: vv-studio.exe does not carry the development product name '$DevProductName'" }
if (-not $Release) { Step "Development build: $studioExe (no installer; use -Release for one)"; exit 0 }

$shipped = @($studioExe) + @(Get-ChildItem -Recurse $stage, $engines -Filter *.exe | ForEach-Object { $_.FullName })
foreach ($exe in $shipped) {
    $text = Get-ExeText $exe
    foreach ($folder in $private.Keys) {
        foreach ($form in @($folder, $folder.Replace("\", "/"), $folder.Replace("\", "\\"))) {
            if (Test-Text $text $form) { throw "privacy check failed: $(Split-Path -Leaf $exe) carries a folder of this computer" }
        }
    }
}
Step "Privacy: $($shipped.Count) executables carry no folder of this computer"

$bundle = Join-Path $desktop "target\release\bundle\nsis"
Step "Installer:"
$installers = @(Get-ChildItem $bundle -Filter "${ReleaseProductName}_*-setup.exe")
if (-not $installers) { throw "no installer of '$ReleaseProductName' in $bundle" }
$installers | ForEach-Object {
    $hash = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower()
    Write-Host "    $($_.FullName)"
    Write-Host "    sha256 $hash"
}
