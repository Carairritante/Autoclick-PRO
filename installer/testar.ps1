# Testa dist\AutoClickPro-Setup.exe de ponta a ponta: instalar por cima da versão
# antiga, abrir, baixar a leitura de tela, atualizar com o app aberto, desinstalar
# mantendo os perfis e atualizar da 2.10.0, que trazia a leitura de tela junto.
#
# APAGA a instalação e os perfis deste usuário do Windows. Feito para a máquina
# descartável do GitHub; por isso só roda com -MaquinaDescartavel.
param([switch]$MaquinaDescartavel, [string]$Fotos = "dist\fotos")
$ErrorActionPreference = "Stop"
if (-not $MaquinaDescartavel) { throw "Este teste apaga os perfis do usuário. Leia o início do arquivo." }

$setup = (Resolve-Path "dist\AutoClickPro-Setup.exe").Path
$app = "$env:LOCALAPPDATA\Programs\AutoClick Pro"
$exe = "$app\AutoClickPro.exe"
$readerFolder = "$app\leitura"
$ProgressPreference = "SilentlyContinue"      # a barra deixa os downloads lentos
$old = "$env:LOCALAPPDATA\AutoClickPro"
$desktop = [Environment]::GetFolderPath("Desktop") + "\AutoClick Pro.lnk"
$menu = [Environment]::GetFolderPath("Programs") + "\AutoClick Pro.lnk"
$run = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
New-Item -ItemType Directory -Force $Fotos | Out-Null

function Check([string]$What, [bool]$Ok) {
    if (-not $Ok) { throw "FALHOU: $What" }
    Write-Host "OK  $What"
}

function Run-Setup([string]$Tasks, [string]$Extra = "", [string]$File = $setup) {
    $p = Start-Process $File "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=`"$PWD\dist\setup.log`" /TASKS=`"$Tasks`" $Extra" -PassThru
    if (-not $p.WaitForExit(300000)) { throw "O instalador travou" }
    Check "instalador terminou sem erro (código $($p.ExitCode))" ($p.ExitCode -eq 0)
}

# O próprio app confere as peças dele (core/selfcheck.py)
function Check-Parts([bool]$Reader) {
    Remove-Item dist\verificacao.txt -ErrorAction SilentlyContinue
    $p = Start-Process $exe "--verificar `"$PWD\dist\verificacao.txt`"" -PassThru
    $ended = $p.WaitForExit(180000)
    $found = if (Test-Path dist\verificacao.txt) { Get-Content dist\verificacao.txt -Encoding UTF8 }
    $found | Write-Host
    Check "todas as peças funcionam" ($ended -and $p.ExitCode -eq 0)
    Check "leitura de tela instalada: $Reader" (($Reader -eq (Test-Path $readerFolder)) -and
        ($Reader -eq [bool]($found -match "busca de imagem")) -and ($Reader -eq [bool]($found -match "em português")))
}

# A chave Run pode nem existir em um Windows recém-criado
function Startup-Entry { (Get-ItemProperty $run -ErrorAction SilentlyContinue).AutoClickPro }

function App-Process { Get-Process AutoClickPro -ErrorAction SilentlyContinue }

function Wait-Until([scriptblock]$Condition, [int]$Seconds = 60) {
    for ($i = 0; $i -lt $Seconds * 2; $i++) { if (& $Condition) { return $true }; Start-Sleep -Milliseconds 500 }
    return $false
}

function Screenshot([string]$Name) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $area = [System.Windows.Forms.SystemInformation]::VirtualScreen
    $image = New-Object System.Drawing.Bitmap $area.Width, $area.Height
    $g = [System.Drawing.Graphics]::FromImage($image)
    try { $g.CopyFromScreen($area.Location, [System.Drawing.Point]::Empty, $area.Size); $image.Save("$PWD\$Fotos\$Name.png") }
    catch { Write-Warning "Sem foto de ${Name}: $_" }
    finally { $g.Dispose(); $image.Dispose() }
}

Write-Host "`n== Por cima da versão do instalar.bat"
foreach ($folder in "core", "studio", "ui", "assets", "profiles") {
    New-Item -ItemType Directory -Force "$old\$folder" | Out-Null
    Set-Content "$old\$folder\antigo.txt" "x"
}
foreach ($file in "AutoClickPro.py", "requirements.txt", "desinstalar.bat") { Set-Content "$old\$file" "x" }
Set-Content "$old\profiles\slot1.json" '{"meu": "macro"}'
# Endereço que não responde: a instalação tem de continuar sem a leitura de tela
Run-Setup "desktopicon,leitura" "/LEITURA=http://127.0.0.1:1/nada.zip"
Check "programa instalado" (Test-Path $exe)
Check "atalhos criados" ((Test-Path $desktop) -and (Test-Path $menu))
Check "programa antigo removido" (-not ((Test-Path "$old\AutoClickPro.py") -or (Test-Path "$old\core") -or (Test-Path "$old\desinstalar.bat")))
Check "perfil mantido" ((Get-Content "$old\profiles\slot1.json") -eq '{"meu": "macro"}')
Check "não abre com o Windows sem pedir" (-not (Startup-Entry))

Write-Host "`n== Peças do programa"
Check-Parts $false

Write-Host "`n== Abrir"
Start-Process $exe
Check "janela aberta" (Wait-Until { (App-Process).MainWindowTitle -like "AutoClick Pro*" })
Start-Sleep 4
Screenshot "app"
Check "sem erros ao abrir" ((App-Process) -and -not (Test-Path "$old\error.log"))

Write-Host "`n== Atualizar com o app aberto e baixar a leitura de tela"
$server = Start-Process python "-m http.server 8123 --bind 127.0.0.1 --directory dist" -PassThru -WindowStyle Hidden
Start-Sleep 3
Remove-Item "$old\profiles\session.json" -ErrorAction SilentlyContinue
Set-Content "$app\_internal\sobra.txt" "x"
Run-Setup "desktopicon,startup,leitura" "/LEITURA=http://127.0.0.1:8123/AutoClickPro-Leitura.zip"
Stop-Process $server.Id
Check "app fechado" (-not (App-Process))
Check "app salvou antes de fechar" (Test-Path "$old\profiles\session.json")
Check "sobras da versão anterior removidas" (-not (Test-Path "$app\_internal\sobra.txt"))
Check "abre com o Windows" ((Startup-Entry) -eq "`"$exe`" --bandeja")

Check-Parts $true

Write-Host "`n== Abrir escondido, como ao ligar o Windows"
Start-Process $exe "--bandeja"
Start-Sleep 10
Check "aberto sem janela" ((App-Process) -and -not (App-Process).MainWindowTitle)
Start-Process $exe
Check "abrir de novo mostra a mesma janela" (Wait-Until { @(App-Process).Count -eq 1 -and (App-Process).MainWindowTitle } 20)

Write-Host "`n== Atualizar pelo próprio app"
# Os mesmos argumentos de SETUP_ARGS, em core/updates.py, com o app ainda aberto
$before = (App-Process).Id
$p = Start-Process $setup "/SILENT /NORESTART /REABRIR=1" -PassThru
Check "instalador terminou sem perguntar nada" ($p.WaitForExit(300000) -and $p.ExitCode -eq 0)
Check "app reaberto sozinho" (Wait-Until { (App-Process).MainWindowTitle -like "AutoClick Pro*" })
Check "é o app novo" (@(App-Process).Count -eq 1 -and (App-Process).Id -ne $before)
Check "continua abrindo com o Windows" ((Startup-Entry) -eq "`"$exe`" --bandeja")
Check "leitura de tela mantida" (Test-Path "$readerFolder\cv2")
Check "atalhos mantidos" ((Test-Path $desktop) -and (Test-Path $menu))

Write-Host "`n== Desinstalar com o app aberto"
Start-Process "$app\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
Check "programa removido" (Wait-Until { -not (Test-Path $exe) })
Check "pasta e atalhos removidos" (Wait-Until { -not ((Test-Path $app) -or (Test-Path $desktop) -or (Test-Path $menu)) } 20)
Check "não abre mais com o Windows" (-not (Startup-Entry))
Check "perfil mantido" ((Get-Content "$old\profiles\slot1.json") -eq '{"meu": "macro"}')

Write-Host "`n== Atualizar da 2.10.0, sem baixar nada"
Invoke-WebRequest "https://github.com/Carairritante/Autoclick-PRO/releases/download/v2.10.0/AutoClickPro-Setup.exe" -OutFile dist\antigo.exe -UseBasicParsing
Run-Setup "" "" (Resolve-Path dist\antigo.exe).Path
Check "a 2.10.0 traz a leitura junto" (Test-Path "$app\tesseract\tesseract.exe")
Run-Setup "" "/LEITURA=http://127.0.0.1:1/nada.zip"
Check-Parts $true
Check "sem cópia repetida" (-not ((Test-Path "$app\tesseract") -or (Test-Path "$app\_internal\cv2")))
Start-Process "$app\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
Check "tudo removido" (Wait-Until { -not (Test-Path $app) })

Write-Host "`n== Foto da primeira tela do instalador"
Start-Process $setup
Start-Sleep 8
Screenshot "instalador"
Get-Process "AutoClickPro-Setup*" | Stop-Process -Force
Write-Host "`nTudo certo."
