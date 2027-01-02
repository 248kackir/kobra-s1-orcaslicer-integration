<#
Installer for the Anycubic Kobra S1 & ACE Pro integration for OrcaSlicer.
It only adds files: existing presets are never overwritten. Start it with:
  Install.cmd            standard Kobra S1 with a 0.4 hardened steel (HS) nozzle
  Install-FlowTech.cmd   the author's printer: Micro Swiss FlowTech hotend and Funssor bed kit

  -Setup       standard or flowtech; set by the files above
  -PrinterIP   printer address (asked for if missing)
  -Language    en or pl (default: Windows language)
  -PrinterFix  only install the optional kobra.py fix on the printer
  -Yes         do not ask questions (never installs the printer fix on its own)
  -OrcaData, -OrcaDir, -Ssh, -NoOrcaCheck   for portable installs and tests
#>
param(
    [ValidateSet('standard', 'flowtech')][string]$Setup = 'standard',
    [string]$PrinterIP = '',
    [ValidateSet('', 'en', 'pl')][string]$Language = '',
    [switch]$PrinterFix,
    [switch]$Yes,
    [string]$OrcaData = (Join-Path $env:APPDATA 'OrcaSlicer'),
    [string]$OrcaDir = '',
    [string]$Ssh = (Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe'),
    [switch]$NoOrcaCheck
)
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
$Root = $PSScriptRoot
# Folders are installed in this order and the first preset of a given name wins, so FlowTech values come before the standard ones.
if ($Setup -eq 'flowtech') {
    $Starter = 'Install-FlowTech.cmd'
    $PrinterPreset = 'Anycubic Kobra S1 0.4 FlowTech'
    $Folders = 'profiles-flowtech\printer', 'profiles-flowtech\filaments', 'profiles\filaments', 'profiles\process', 'profiles\drying'
} else {
    $Starter = 'Install.cmd'
    $PrinterPreset = 'Anycubic Kobra S1 0.4 HS'
    $Folders = 'profiles\printer', 'profiles\filaments', 'profiles\process', 'profiles\drying'
}
$PresetTypes = @{ printer = 'machine'; filaments = 'filament'; process = 'process'; drying = 'filament' }
$OrcaVersion = '2.5.5'
$RinkhalsVersion = '20261214_01_test'
$Md5Original = 'cbc0b9c021d046ba1c090acd868934cc'
$Md5Fixed = 'c77cf9e965303032680c6f5749e6e7a2'
if (-not $Language) { $Language = if ((Get-UICulture).TwoLetterISOLanguageName -eq 'pl') { 'pl' } else { 'en' } }

function T([string]$en, [string]$pl) { if ($Language -eq 'pl') { $pl } else { $en } }
function Step([string]$text) { Write-Host ''; Write-Host "== $text" -ForegroundColor Cyan }
function Ok([string]$text) { Write-Host "   [OK] $text" -ForegroundColor Green }
function Warn([string]$text) { Write-Host "   [!]  $text" -ForegroundColor Yellow }
function Stop-Install([string]$text) { Write-Host ''; Write-Host $text -ForegroundColor Red; exit 1 }
function Confirm-Step([string]$text) {
    if ($Yes) { return $true }
    (Read-Host "$text $(T '[y/N]' '[t/N]')").Trim() -match '^(y|yes|t|tak)$'
}
function Write-Text([string]$path, [string]$text) {
    [IO.File]::WriteAllText($path, $text, (New-Object Text.UTF8Encoding $false))
}
function Get-Printer([string]$query) {
    Invoke-RestMethod -Uri "http://${script:PrinterIP}:7125$query" -TimeoutSec 6 -UseBasicParsing
}
function Read-PrinterIP {
    while ($true) {
        if (-not $script:PrinterIP -and -not $Yes) {
            $script:PrinterIP = (Read-Host (T 'Printer IP address (shown on its screen, e.g. 192.0.2.10)' 'Adres IP drukarki (widać go na jej ekranie, np. 192.0.2.10)')).Trim()
        }
        if ($script:PrinterIP -match '^(\d{1,3})(\.\d{1,3}){3}$' -and -not ($script:PrinterIP.Split('.') | Where-Object { [int]$_ -gt 255 })) { return }
        if ($Yes) { Stop-Install (T 'A valid -PrinterIP is required.' 'Potrzebny jest poprawny adres -PrinterIP.') }
        Warn (T 'This is not a valid address. Example: 192.0.2.10' 'To nie jest poprawny adres. Przykład: 192.0.2.10')
        $script:PrinterIP = ''
    }
}

function Install-PrinterFix {
    Step (T 'Printer fix (kobra.py)' 'Poprawka drukarki (kobra.py)')
    $file = Join-Path $Root 'rinkhals\kobra.py'
    if ((Get-FileHash -LiteralPath $file -Algorithm MD5).Hash -ne $Md5Fixed) { Stop-Install (T 'rinkhals\kobra.py is damaged. Download the repository again.' 'Plik rinkhals\kobra.py jest uszkodzony. Pobierz repozytorium ponownie.') }
    if (-not (Test-Path -LiteralPath $Ssh)) { Warn (T 'Windows OpenSSH Client is missing. Add it in Settings > Optional features.' 'Brakuje klienta OpenSSH. Dodaj go w Ustawienia > Funkcje opcjonalne.'); return }
    try { $state = (Get-Printer '/printer/objects/query?print_stats').result.status.print_stats.state }
    catch { Warn (T 'The printer does not respond, so the fix was not installed.' 'Drukarka nie odpowiada, więc poprawki nie wgrano.'); return }
    if ($state -in 'printing', 'paused') { Warn (T 'The printer is busy. Run this again after the print.' 'Drukarka pracuje. Uruchom to ponownie po wydruku.'); return }
    # The printer checks the version itself: an unknown kobra.py is left untouched.
    $remote = "F=/useremain/rinkhals/$RinkhalsVersion/home/rinkhals/apps/40-moonraker/kobra.py; N=/tmp/kobra.new; cat > `$N; " +
        "sum() { md5sum `$1 | cut -c1-32; }; " +
        "if [ ! -f `$F ]; then echo RESULT_VERSION; " +
        "elif [ `$(sum `$F) = $Md5Fixed ]; then echo RESULT_ALREADY; " +
        "elif [ `$(sum `$F) != $Md5Original ]; then echo RESULT_VERSION; " +
        "elif [ `$(sum `$N) != $Md5Fixed ]; then echo RESULT_TRANSFER; " +
        "elif cp -p `$F `$F.oryginal && cp -p `$F `$F.new && cat `$N > `$F.new && [ `$(sum `$F.new) = $Md5Fixed ] && mv `$F.new `$F && sync; then echo RESULT_DONE; " +
        "else rm -f `$F.new; echo RESULT_FAILED; fi; rm -f `$N"
    $out = [IO.Path]::GetTempFileName()
    Write-Host (T '   Enter the printer''s SSH password when asked (see the Rinkhals documentation).' '   Wpisz hasło SSH drukarki, gdy pojawi się pytanie (jest w dokumentacji Rinkhals).')
    try {
        $p = Start-Process -FilePath $Ssh -ArgumentList "root@$PrinterIP `"$remote`"" -RedirectStandardInput $file -RedirectStandardOutput $out -NoNewWindow -Wait -PassThru
        $answer = [string](Get-Content -LiteralPath $out -Raw)
    } finally { Remove-Item -LiteralPath $out -ErrorAction SilentlyContinue }
    if ($answer -match 'RESULT_DONE') { Ok (T 'Installed. The original is kept on the printer as kobra.py.oryginal. Now turn the printer off and on.' 'Wgrane. Oryginał został na drukarce jako kobra.py.oryginal. Teraz wyłącz i włącz drukarkę.') }
    elseif ($answer -match 'RESULT_ALREADY') { Ok (T 'The fix is already installed.' 'Poprawka jest już wgrana.') }
    elseif ($answer -match 'RESULT_VERSION') { Warn (T "This is not the unmodified Rinkhals $RinkhalsVersion file. Nothing was changed." "To nie jest oryginalny plik z Rinkhals $RinkhalsVersion. Niczego nie zmieniono.") }
    else { Warn (T 'The fix was not installed. The previous file is still in use.' 'Poprawki nie wgrano. Nadal działa poprzedni plik.') }
}

# ---------------------------------------------------------------- checks
Write-Host (T 'Anycubic Kobra S1 & ACE Pro integration for OrcaSlicer - installer' 'Integracja Anycubic Kobra S1 i ACE Pro z OrcaSlicerem - instalator') -ForegroundColor White
Write-Host (T "Setup: $PrinterPreset" "Konfiguracja: $PrinterPreset")
foreach ($need in @('kobra_s1_edition.py') + $Folders + 'orca-drying\Anycubic Kobra S1.json' + 'rinkhals\kobra.py') {
    if (-not (Test-Path -LiteralPath (Join-Path $Root $need))) { Stop-Install (T "Missing: $need. Extract the whole ZIP file first, then run $Starter from the extracted folder." "Brakuje: $need. Najpierw rozpakuj cały plik ZIP i uruchom $Starter z rozpakowanego folderu.") }
}
if ($PrinterFix) { Read-PrinterIP; Install-PrinterFix; exit 0 }

Step (T 'Checking OrcaSlicer' 'Sprawdzam OrcaSlicera')
$found = ''
if (-not $OrcaDir) {
    $keys = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*'
    $app = Get-ItemProperty $keys -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -like 'OrcaSlicer*' -and $_.DisplayIcon } | Select-Object -First 1
    if ($app) { $found = [string]$app.DisplayVersion }
    $OrcaDir = if ($app) { Split-Path ($app.DisplayIcon -replace ',\d+$', '').Trim('"') } else { Join-Path $env:ProgramFiles 'OrcaSlicer' }
}
$exe = Join-Path $OrcaDir 'orca-slicer.exe'
if (-not (Test-Path -LiteralPath $exe)) { Stop-Install (T "OrcaSlicer was not found in $OrcaDir. Install version $OrcaVersion first." "Nie znaleziono OrcaSlicera w $OrcaDir. Najpierw zainstaluj wersję $OrcaVersion.") }
$conf = Join-Path $OrcaData 'OrcaSlicer.conf'
if (-not (Test-Path -LiteralPath $conf)) { Stop-Install (T 'Start OrcaSlicer once, finish its setup wizard, close it and run the installer again.' 'Uruchom raz OrcaSlicera, przejdź jego kreator, zamknij go i uruchom instalator ponownie.') }
while (-not $NoOrcaCheck -and (Get-Process -Name 'orca-slicer' -ErrorAction SilentlyContinue)) {
    if ($Yes) { Stop-Install (T 'Close OrcaSlicer first.' 'Najpierw zamknij OrcaSlicera.') }
    Warn (T 'OrcaSlicer is running. Save your project and close it.' 'OrcaSlicer jest uruchomiony. Zapisz projekt i zamknij go.')
    [void](Read-Host (T 'Press Enter when it is closed' 'Naciśnij Enter, gdy będzie zamknięty'))
}
$raw = [IO.File]::ReadAllText($conf)
$settings = $raw.Substring(0, $raw.LastIndexOf('}') + 1)
# Portable installs have no registry entry; the settings file also names the version that wrote it.
if (-not $found) { $found = [regex]::Match($settings, '"header"\s*:\s*"OrcaSlicer ([\d.]+)').Groups[1].Value }
if ($found -like "$OrcaVersion*") { Ok "OrcaSlicer $OrcaVersion" }
else {
    Warn (T "Found OrcaSlicer version '$found'. This project was tested only on $OrcaVersion." "Znaleziono OrcaSlicera w wersji '$found'. Projekt sprawdzano tylko na $OrcaVersion.")
    if (-not (Confirm-Step (T 'Continue anyway?' 'Kontynuować mimo to?'))) { exit 1 }
}
if ($settings -notmatch '"Anycubic Kobra S1"') { Stop-Install (T 'Add the "Anycubic Kobra S1" printer (0.4 nozzle) in OrcaSlicer first, close it and run the installer again. The presets are based on it.' 'Najpierw dodaj w OrcaSlicerze drukarkę „Anycubic Kobra S1” (dysza 0.4), zamknij go i uruchom instalator ponownie. Profile są na niej oparte.') }
$account = if ($settings -match '"preset_folder"\s*:\s*"([^"\\/]+)"') { $Matches[1] } else { 'default' }
$userDir = Join-Path $OrcaData "user\$account"
$pluginDir = Join-Path $OrcaData 'orca_plugins\kobra_s1_edition.py'

Step (T 'Printer' 'Drukarka')
Read-PrinterIP
try { [void](Get-Printer '/server/info'); Ok (T "$PrinterIP responds" "$PrinterIP odpowiada") }
catch {
    Warn (T "$PrinterIP does not respond on port 7125. Check that the printer is on, Rinkhals is running and the address is correct." "$PrinterIP nie odpowiada na porcie 7125. Sprawdź, czy drukarka jest włączona, Rinkhals działa i adres jest poprawny.")
    if (-not (Confirm-Step (T 'Continue anyway?' 'Kontynuować mimo to?'))) { exit 1 }
}

# ---------------------------------------------------------------- install
Step (T 'Backup' 'Kopia zapasowa')
$backup = Join-Path "$OrcaData-KobraS1-backup" (Get-Date -Format 'yyyyMMdd-HHmmss')
[void](New-Item -ItemType Directory -Force -Path $backup)
Copy-Item -LiteralPath $conf -Destination $backup
if (Test-Path -LiteralPath $userDir) { Copy-Item -LiteralPath $userDir -Destination (Join-Path $backup 'user') -Recurse }
if (Test-Path -LiteralPath $pluginDir) { Copy-Item -LiteralPath $pluginDir -Destination (Join-Path $backup 'plugin') -Recurse }
Ok $backup

Step (T 'Plugin' 'Wtyczka')
$source = Join-Path $Root 'kobra_s1_edition.py'
$head = [IO.File]::ReadAllText($source)
$version = [regex]::Match($head, '(?m)^# version = "([^"]+)"').Groups[1].Value
$name = [regex]::Match($head, '(?m)^# name = "([^"]+)"').Groups[1].Value
$target = Join-Path $pluginDir 'kobra_s1_edition.py'
if ((Test-Path -LiteralPath $target) -and (Get-FileHash -LiteralPath $target).Hash -eq (Get-FileHash -LiteralPath $source).Hash) { Ok (T "$name $version is already installed" "$name $version jest już zainstalowana") }
else {
    [void](New-Item -ItemType Directory -Force -Path $pluginDir)
    Copy-Item -LiteralPath $source -Destination $target -Force
    # Enabled, but with no permissions: OrcaSlicer asks for them itself.
    $state = [ordered]@{ capabilities = @(); enabled = $true; installed_from = 'local'; installed_version = $version
        permissions = [ordered]@{ events = @(); fs_read = @(); fs_readwrite = @(); full_access = $false; network_http = @(); network_socket = @(); process = @(); threading = $false }
        plugin_name = $name }
    Write-Text (Join-Path $pluginDir '.install_state.json') (ConvertTo-Json $state -Depth 5)
    Ok "$name $version"
}

Step (T 'Presets' 'Profile')
$installed = @{}
foreach ($folder in $Folders) {
    $kind = Split-Path $folder -Leaf
    $dir = Join-Path $userDir $PresetTypes[$kind]
    [void](New-Item -ItemType Directory -Force -Path $dir)
    $added = 0; $kept = @()
    foreach ($file in Get-ChildItem -LiteralPath (Join-Path $Root $folder) -Filter '*.json') {
        $text = [IO.File]::ReadAllText($file.FullName)
        $preset = ($text | ConvertFrom-Json).name   # OrcaSlicer needs the file named after the preset
        $path = Join-Path $dir "$preset.json"
        if ($installed[$path]) { continue }
        if ((Test-Path -LiteralPath $path) -or (Test-Path -LiteralPath (Join-Path $dir "base\$preset.json"))) { $kept += $preset; continue }
        if ($kind -eq 'printer') { $text = ([regex]'\{').Replace($text, "{`n    `"print_host`": `"$PrinterIP`",", 1) }
        Write-Text $path $text
        $installed[$path] = $true
        $added++
    }
    Ok (T "${folder}: $added added, $($kept.Count) already there (left unchanged)" "${folder}: dodano $added, już było $($kept.Count) (bez zmian)")
    if ($folder -eq 'profiles-flowtech\filaments' -and $kept) {
        Warn (T "These presets already existed, so their FlowTech values were not applied: $($kept -join ', '). To get them, delete these presets in OrcaSlicer and run the installer again." "Te profile już istniały, więc nie dostały wartości dla FlowTech: $($kept -join ', '). Aby je dostać, usuń te profile w Orce i uruchom instalator ponownie.")
    }
}

Step (T 'Drying window file' 'Plik okna suszenia')
$dry = Join-Path $Root 'orca-drying\Anycubic Kobra S1.json'
$dryTarget = Join-Path $OrcaDir 'resources\printers\Anycubic Kobra S1.json'
$same = { (Test-Path -LiteralPath $dryTarget) -and (Get-FileHash -LiteralPath $dryTarget).Hash -eq (Get-FileHash -LiteralPath $dry).Hash }
if (& $same) { Ok (T 'Already there' 'Już jest') }
else {
    try { Copy-Item -LiteralPath $dry -Destination $dryTarget -Force }
    catch {
        Write-Host (T '   Windows will ask for permission: one file goes to the OrcaSlicer folder.' '   Windows zapyta o zgodę: jeden plik trafi do folderu OrcaSlicera.')
        $q = { param($s) "'" + $s.Replace("'", "''") + "'" }
        $cmd = "Copy-Item -LiteralPath $(& $q $dry) -Destination $(& $q $dryTarget) -Force"
        try { Start-Process powershell.exe -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile', '-EncodedCommand', ([Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($cmd))) } catch { }
    }
    if (& $same) { Ok (T 'Installed' 'Wgrany') }
    else { Warn (T 'Not installed. Everything else works, but drying cannot be started from OrcaSlicer. Run the installer again to retry.' 'Nie wgrano. Reszta działa, ale suszenia nie uruchomisz z OrcaSlicera. Aby spróbować ponownie, uruchom instalator jeszcze raz.') }
}

if (-not $Yes) {
    Write-Host ''
    Write-Host (T "Optional printer fix, only for Rinkhals ${RinkhalsVersion}: no error 10101 after stopping a print, bed levelling switch, real light state." "Opcjonalna poprawka drukarki, tylko dla Rinkhals ${RinkhalsVersion}: brak błędu 10101 po zatrzymaniu druku, przełącznik poziomowania, prawdziwy stan światła.")
    if (Confirm-Step (T 'Install it on the printer now?' 'Wgrać ją teraz na drukarkę?')) { Install-PrinterFix }
}

Step (T 'Done. Now in OrcaSlicer:' 'Gotowe. Teraz w OrcaSlicerze:')
Write-Host (T '   1. Start OrcaSlicer and allow the plugin to connect to the printer.' '   1. Uruchom OrcaSlicera i pozwól wtyczce połączyć się z drukarką.')
Write-Host (T "   2. Select the printer `"$PrinterPreset`"." ('   2. Wybierz drukarkę „' + $PrinterPreset + '”.'))
Write-Host (T '   3. Open the Device tab, then click the filament sync button.' '   3. Otwórz zakładkę Urządzenie, a potem kliknij synchronizację filamentów.')
exit 0
