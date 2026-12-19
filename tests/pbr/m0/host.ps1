# Local-only evidence. Leave machine paths out of published summaries.
$ErrorActionPreference = 'Stop'
$tools = @('git.exe','tar.exe','MSBuild.exe','cl.exe','link.exe','lib.exe','dumpbin.exe','cmake.exe','ninja.exe')
$paths = foreach ($tool in $tools) { (Get-Command $tool -CommandType Application | Select-Object -First 1).Source }
$paths += "$env:WindowsSdkDir\bin\$env:WindowsSDKVersion\x64\dxc.exe"
$paths += "$env:WindowsSdkDir\bin\$env:WindowsSDKVersion\x64\dxcompiler.dll"
$paths += "$env:WINDIR\System32\d3d12.dll", "$env:WINDIR\System32\d3d12core.dll", "$env:WINDIR\System32\dxgi.dll"
$files = foreach ($path in $paths) {
    $item = Get-Item -LiteralPath $path
    [ordered]@{ name = $item.Name; path = $item.FullName; version = $item.VersionInfo.FileVersion;
        sha256 = (Get-FileHash -LiteralPath $path).Hash.ToLowerInvariant() }
}
$build = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
[ordered]@{
    utc = [DateTime]::UtcNow.ToString('o')
    os = Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber, OSArchitecture, TotalVisibleMemorySize
    release = $build.DisplayVersion
    patch = $build.UBR
    cpu = Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors
    adapters = @(Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, CurrentHorizontalResolution, CurrentVerticalResolution, CurrentRefreshRate)
    power = (powercfg.exe /getactivescheme)
    sdk = $env:WindowsSDKVersion
    toolset = $env:VCToolsVersion
    vs = $env:VSCMD_VER
    architecture = $env:VSCMD_ARG_TGT_ARCH
    tools = $files
} | ConvertTo-Json -Depth 5
