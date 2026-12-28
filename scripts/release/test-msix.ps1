# Installs a test-signed copy of the Microsoft Store package and checks that the
# app starts its sidecar from there and keeps its data inside the package folder.
# Needs an elevated Windows PowerShell and trusts the throwaway certificate only
# until the end of the script.
param(
    [Parameter(Mandatory = $true)]
    [string]$Package
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$manifestPath = Join-Path $PSScriptRoot '..\..\app\src-tauri\microsoft-store\AppxManifest.xml'
[xml]$manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8
$identity = $manifest.Package.Identity
$work = Join-Path ([IO.Path]::GetTempPath()) "unname-msix-$([guid]::NewGuid())"
New-Item -ItemType Directory -Path $work | Out-Null
$copy = Join-Path $work 'test.msix'
Copy-Item -LiteralPath $Package -Destination $copy

$signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" |
    Sort-Object { [version]$_.Directory.Parent.Name } | Select-Object -Last 1
if (-not $signtool) { throw 'signtool.exe is missing; install the Windows SDK.' }

# Windows deletes only the package folder on uninstall. A folder from an installer
# version would hide a leak, so the check needs a PC without one.
$identifier = (Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\..\app\src-tauri\tauri.conf.json') -Raw -Encoding UTF8 |
    ConvertFrom-Json).identifier
$outside = Join-Path $env:LOCALAPPDATA $identifier
$checkOutside = -not (Test-Path -LiteralPath $outside)

$certificate = $null
$trusted = $null
$installed = $null
try {
    # The certificate subject must equal the publisher in the manifest.
    $certificate = New-SelfSignedCertificate -Type Custom -Subject $identity.Publisher `
        -KeyUsage DigitalSignature -CertStoreLocation 'Cert:\CurrentUser\My' `
        -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.3', '2.5.29.19={text}')
    $public = Join-Path $work 'test.cer'
    Export-Certificate -Cert $certificate -FilePath $public | Out-Null
    $trusted = Import-Certificate -FilePath $public -CertStoreLocation 'Cert:\LocalMachine\TrustedPeople'

    & $signtool.FullName sign /fd SHA256 /sha1 $certificate.Thumbprint $copy
    if ($LASTEXITCODE -ne 0) { throw "signtool failed with exit code $LASTEXITCODE." }

    Add-AppxPackage -Path $copy
    $installed = Get-AppxPackage -Name $identity.Name
    if (-not $installed) { throw 'The package is not installed.' }

    # Starting it like the Start menu does gives the app its package identity.
    $application = $manifest.Package.Applications.Application.Id
    Start-Process "shell:AppsFolder\$($installed.PackageFamilyName)!$application"

    $listener = $null
    $deadline = (Get-Date).AddMinutes(3)
    while (-not $listener -and (Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 1
        $sidecars = @(Get-Process -Name 'presidio-sidecar' -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -like "$($installed.InstallLocation)\*" })
        foreach ($sidecar in $sidecars) {
            $listener = Get-NetTCPConnection -State Listen -OwningProcess $sidecar.Id -ErrorAction SilentlyContinue |
                Select-Object -First 1
            if ($listener) { break }
        }
    }
    if (-not $listener) {
        $running = @(Get-Process -Name 'unname', 'presidio-sidecar' -ErrorAction SilentlyContinue |
            ForEach-Object { "$($_.Name) ($($_.Path))" })
        throw "The packaged app started no listening sidecar within 3 minutes. Running: $($running -join ', ')"
    }
    if ($listener.LocalAddress -ne '127.0.0.1') { throw "The sidecar listens on $($listener.LocalAddress)." }
    Start-Sleep -Seconds 3
    if (-not (Get-Process -Name 'unname' -ErrorAction SilentlyContinue)) { throw 'The packaged app did not stay open.' }
    $inside = Join-Path $env:LOCALAPPDATA "Packages\$($installed.PackageFamilyName)\LocalCache\Local\$identifier"
    foreach ($folder in 'EBWebView', 'job-temp.noindex') {
        if (-not (Test-Path -LiteralPath (Join-Path $inside $folder))) { throw "$folder is missing in the package folder." }
    }
    if ($checkOutside -and (Test-Path -LiteralPath $outside)) {
        throw "The packaged app wrote outside of its folder: $((Get-ChildItem -LiteralPath $outside -Force).Name -join ', ')"
    }
    Write-Host "The Microsoft Store package $($installed.PackageFullName) starts with its sidecar."
}
finally {
    if ($installed) {
        Get-Process -Name 'unname', 'presidio-sidecar' -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -like "$($installed.InstallLocation)\*" } |
            Stop-Process -Force -ErrorAction SilentlyContinue
        Remove-AppxPackage -Package $installed.PackageFullName
    }
    if ($trusted) { Remove-Item -LiteralPath "Cert:\LocalMachine\TrustedPeople\$($trusted.Thumbprint)" }
    if ($certificate) { Remove-Item -LiteralPath "Cert:\CurrentUser\My\$($certificate.Thumbprint)" }
    Remove-Item -LiteralPath $work -Recurse -Force
}
