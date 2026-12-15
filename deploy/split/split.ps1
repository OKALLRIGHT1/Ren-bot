# Ren-bot / Live2D-Suzu v2.0 — Generic Split Brain / Remote Client Helper (Windows PowerShell)
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("CheckBrain", "CheckQt", "InitKey", "Brain", "Qt", "Tunnel", "Client")]
    [string]$Mode,
    [string]$Python = "python",
    [ValidateRange(1, 65535)][int]$Port,
    [ValidateRange(1, 65535)][int]$BrainPort = 18098,
    [ValidateRange(1, 65535)][int]$WebUiPort = 18097,
    [ValidateRange(1, 65535)][int]$BrainWebUiPort = 8097,
    [ValidateRange(1, 65535)][int]$GuiWsPort = 18096,
    [ValidateRange(1, 65535)][int]$BrainGuiWsPort = 18096,
    [string]$KeyFile,
    [string]$Target,
    [switch]$WithLive2D,
    [switch]$NoWebUiForward,
    [switch]$NoGuiWsForward
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path
$oldPort = $env:SUZU_DESKTOP_PORT
$oldKey = $env:SUZU_DESKTOP_KEY_FILE
$oldWebUi = $env:SUZU_REMOTE_WEBUI_URL
$oldGuiHttp = $env:SUZU_REMOTE_GUI_HTTP_URL
$oldLaunchLive2d = $env:SUZU_ATTACHED_LAUNCH_LIVE2D

Push-Location -LiteralPath $root
try {
    if ($PSBoundParameters.ContainsKey("Port")) {
        $env:SUZU_DESKTOP_PORT = "$Port"
    }
    if ($PSBoundParameters.ContainsKey("KeyFile") -and $KeyFile) {
        $env:SUZU_DESKTOP_KEY_FILE = $KeyFile
    }
    $dotenv = "from dotenv import load_dotenv; load_dotenv('.env')"

    if ($Mode -eq "Tunnel") {
        if (!$Target -or $Target -notmatch '^[a-zA-Z0-9_][a-zA-Z0-9_@.-]*$') {
            throw "Specify -Target with your SSH host alias or user@hostname."
        }
        if (!$PSBoundParameters.ContainsKey("Port")) {
            $localPort = & $Python -B -c "$dotenv; from services.gui_api.desktop_pairing import configured_port; print(configured_port())"
            if ($LASTEXITCODE -ne 0) { throw "Cannot resolve local desktop port." }
            $Port = [int]$localPort
        }
        $sshArgs = @("-N", "-T", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=3")
        $sshArgs += @("-L", ("127.0.0.1:{0}:127.0.0.1:{1}" -f $Port, $BrainPort))
        if (-not $NoWebUiForward) {
            $sshArgs += @("-L", ("127.0.0.1:{0}:127.0.0.1:{1}" -f $WebUiPort, $BrainWebUiPort))
        }
        if (-not $NoGuiWsForward) {
            $sshArgs += @("-L", ("127.0.0.1:{0}:127.0.0.1:{1}" -f $GuiWsPort, $BrainGuiWsPort))
        }
        $sshArgs += $Target
        & ssh.exe @sshArgs
    } elseif ($Mode -eq "Client") {
        if (!$Target -or $Target -notmatch '^[a-zA-Z0-9_][a-zA-Z0-9_@.-]*$') {
            throw "Specify -Target with your SSH host alias or user@hostname."
        }
        if (!$PSBoundParameters.ContainsKey("Port")) {
            $localPort = & $Python -B -c "$dotenv; from services.gui_api.desktop_pairing import configured_port; print(configured_port())"
            if ($LASTEXITCODE -ne 0) { throw "Cannot resolve local desktop port." }
            $Port = [int]$localPort
        }
        $clientArgs = @(
            "-B", ".\deploy\split\client_supervisor.py",
            "--target", $Target,
            "--forward", "$Port", "$BrainPort"
        )
        if (-not $NoWebUiForward) {
            $clientArgs += @("--forward", "$WebUiPort", "$BrainWebUiPort")
            $env:SUZU_REMOTE_WEBUI_URL = "http://127.0.0.1:$WebUiPort/webui/"
            $env:SUZU_REMOTE_GUI_HTTP_URL = "http://127.0.0.1:$WebUiPort"
        }
        if (-not $NoGuiWsForward) {
            $clientArgs += @("--forward", "$GuiWsPort", "$BrainGuiWsPort")
        }
        if ($WithLive2D) { $clientArgs += "--with-live2d" }
        & $Python @clientArgs
    } elseif ($Mode -in @("CheckBrain", "CheckQt")) {
        $check = if ($Mode -eq "CheckBrain") {
            "import aiohttp, chromadb, openai, websockets.sync.server"
        } else {
            "from PySide6 import QtWidgets, QtWebSockets; assert hasattr(QtWebSockets.QWebSocket, 'errorOccurred')"
        }
        & $Python -B -c "$dotenv; import sys; print(sys.executable, sys.version); $check; from services.gui_api.desktop_pairing import endpoint; print('Pairing file OK. Local port:', endpoint()[0])"
    } else {
        $flags = @{ InitKey = "--init-desktop-key"; Brain = "--brain-server"; Qt = "--connect-qt" }
        $runArgs = @("-B", ".\boot.py", $flags[$Mode])
        if ($Mode -eq "Qt" -and $WithLive2D) {
            $runArgs += "--with-live2d"
        }
        & $Python @runArgs
    }
    $rc = $LASTEXITCODE
} finally {
    Pop-Location
    $env:SUZU_DESKTOP_PORT = $oldPort
    $env:SUZU_DESKTOP_KEY_FILE = $oldKey
    $env:SUZU_REMOTE_WEBUI_URL = $oldWebUi
    $env:SUZU_REMOTE_GUI_HTTP_URL = $oldGuiHttp
    $env:SUZU_ATTACHED_LAUNCH_LIVE2D = $oldLaunchLive2d
}
exit $rc
