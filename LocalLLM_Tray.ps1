#requires -Version 5.1
# LocalLLM System Tray Switch for llama-swap + TabbyAPI (Qwen4-35B EXL3)
# Default startup state: proxy running in standby (0 MB VRAM, no model loaded)

$ErrorActionPreference = "SilentlyContinue"

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

# Win32 DPI awareness + fast GlobalMemoryStatusEx + DestroyIcon
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;

public static class NativeWin32 {
    [DllImport("user32.dll")]
    public static extern bool SetProcessDPIAware();

    [DllImport("user32.dll", SetLastError = true)]
    public static extern bool DestroyIcon(IntPtr hIcon);

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Auto)]
    public class MEMORYSTATUSEX {
        public uint dwLength;
        public uint dwMemoryLoad;
        public ulong ullTotalPhys;
        public ulong ullAvailPhys;
        public ulong ullTotalPageFile;
        public ulong ullAvailPageFile;
        public ulong ullTotalVirtual;
        public ulong ullAvailVirtual;
        public ulong ullAvailExtendedVirtual;
        public MEMORYSTATUSEX() {
            this.dwLength = (uint)Marshal.SizeOf(typeof(MEMORYSTATUSEX));
        }
    }

    [return: MarshalAs(UnmanagedType.Bool)]
    [DllImport("kernel32.dll", CharSet = CharSet.Auto, SetLastError = true)]
    public static extern bool GlobalMemoryStatusEx([In, Out] MEMORYSTATUSEX lpBuffer);

    public static void GetMemoryGiB(out double usedGiB, out double freeGiB, out double totalGiB) {
        var mem = new MEMORYSTATUSEX();
        if (GlobalMemoryStatusEx(mem)) {
            totalGiB = mem.ullTotalPhys / 1073741824.0;
            freeGiB = mem.ullAvailPhys / 1073741824.0;
            usedGiB = totalGiB - freeGiB;
        } else {
            usedGiB = 0; freeGiB = 0; totalGiB = 0;
        }
    }
}
"@ -ErrorAction SilentlyContinue

try { [NativeWin32]::SetProcessDPIAware() | Out-Null } catch {}

[System.Windows.Forms.Application]::EnableVisualStyles()

# --- Single-instance mutex ---
$createdNew = $false
$mutex = New-Object System.Threading.Mutex($true, "Local\LocalLLM_Tray_Switch_Singleton", [ref]$createdNew)
if (-not $createdNew) {
    try { Start-Process "http://127.0.0.1:5000/ui/" } catch {}
    exit 0
}

# --- Paths & Constants ---
$script:BaseDir      = $PSScriptRoot
$script:ConfigPath   = Join-Path $script:BaseDir "llama-swap.yaml"
$script:LogDir       = Join-Path $script:BaseDir "logs"
$script:LogOut       = Join-Path $script:LogDir "llama-swap.out.log"
$script:LogErr       = Join-Path $script:LogDir "llama-swap.err.log"
$script:VbsLauncher  = Join-Path $script:BaseDir "本地LLM开关.vbs"
$script:ListenAddr   = "127.0.0.1:5000"
$script:BaseUrl      = "http://127.0.0.1:5000"
$script:StartupLink  = Join-Path ([Environment]::GetFolderPath("Startup")) "本地LLM开关.lnk"

# llama-swap.exe lookup: same folder -> PATH -> Scoop
$script:SwapExe = Join-Path $script:BaseDir "llama-swap.exe"
if (-not (Test-Path $script:SwapExe)) {
    $cmd = Get-Command llama-swap.exe -ErrorAction SilentlyContinue
    if ($cmd) { $script:SwapExe = $cmd.Source }
    else { $script:SwapExe = Join-Path $env:USERPROFILE "scoop\apps\llama-swap\current\llama-swap.exe" }
}

# --- Shared Runtime State ---
$script:State = [hashtable]::Synchronized(@{
    ProxyUp       = $false
    ProxyPid      = 0
    RunningModel  = ""
    RunningState  = "idle"   # idle | loading | ready | paused | offline
    RunningProxy  = ""
    Paused        = $false
    BusyAction    = $false
    BusyLabel     = ""
    VramUsedMiB   = -1
    VramTotalMiB  = -1
    VramFreeMiB   = -1
    RamUsedGiB    = 0.0
    RamFreeGiB    = 0.0
    RamTotalGiB   = 0.0
    PollInFlight  = $false
    Exiting       = $false
})

# --- Helpers: Create Crisp Dynamic Status Icons ---
$script:IconHandles = New-Object System.Collections.ArrayList

function New-StatusIcon {
    param(
        [string]$Kind  # idle | loading | ready | paused | offline
    )
    $bmp = New-Object System.Drawing.Bitmap(32, 32)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.Clear([System.Drawing.Color]::Transparent)

    # Dark rounded badge background
    $bgColor = [System.Drawing.Color]::FromArgb(245, 30, 34, 42)
    $borderColor = [System.Drawing.Color]::FromArgb(255, 90, 98, 112)
    $dotColor = [System.Drawing.Color]::FromArgb(255, 148, 163, 184)

    switch ($Kind) {
        "ready"   {
            $borderColor = [System.Drawing.Color]::FromArgb(255, 34, 197, 94)
            $dotColor    = [System.Drawing.Color]::FromArgb(255, 74, 222, 128)
        }
        "loading" {
            $borderColor = [System.Drawing.Color]::FromArgb(255, 245, 158, 11)
            $dotColor    = [System.Drawing.Color]::FromArgb(255, 251, 191, 36)
        }
        "paused"  {
            $borderColor = [System.Drawing.Color]::FromArgb(255, 239, 68, 68)
            $dotColor    = [System.Drawing.Color]::FromArgb(255, 248, 113, 113)
        }
        "offline" {
            $borderColor = [System.Drawing.Color]::FromArgb(255, 100, 100, 100)
            $dotColor    = [System.Drawing.Color]::FromArgb(255, 120, 120, 120)
        }
    }

    $bgBrush = New-Object System.Drawing.SolidBrush($bgColor)
    $pen = New-Object System.Drawing.Pen($borderColor, 2.5)
    $g.FillEllipse($bgBrush, 2, 2, 28, 28)
    $g.DrawEllipse($pen, 2, 2, 28, 28)

    $fgBrush = New-Object System.Drawing.SolidBrush($dotColor)
    if ($Kind -eq "paused") {
        # Draw pause bars ||
        $g.FillRectangle($fgBrush, 10, 9, 4, 14)
        $g.FillRectangle($fgBrush, 18, 9, 4, 14)
    } elseif ($Kind -eq "idle") {
        # Draw hollow ring to show 0-VRAM sleep standby
        $ringPen = New-Object System.Drawing.Pen($dotColor, 3.0)
        $g.DrawEllipse($ringPen, 10, 10, 12, 12)
        $ringPen.Dispose()
    } else {
        # Draw solid status dot (green = ready, amber = loading)
        $g.FillEllipse($fgBrush, 9, 9, 14, 14)
    }

    $fgBrush.Dispose()
    $pen.Dispose()
    $bgBrush.Dispose()
    $g.Dispose()

    $hIcon = $bmp.GetHicon()
    [void]$script:IconHandles.Add($hIcon)
    $icon = [System.Drawing.Icon]::FromHandle($hIcon)
    $bmp.Dispose()
    return $icon
}

$script:Icons = @{
    idle    = New-StatusIcon -Kind "idle"
    loading = New-StatusIcon -Kind "loading"
    ready   = New-StatusIcon -Kind "ready"
    paused  = New-StatusIcon -Kind "paused"
    offline = New-StatusIcon -Kind "offline"
}

# --- Helpers: Proxy Process Management ---
function Test-ProxyAlive {
    try {
        $req = [System.Net.WebRequest]::Create("$($script:BaseUrl)/running")
        $req.Timeout = 1500
        $resp = $req.GetResponse()
        $resp.Close()
        return $true
    } catch {
        return $false
    }
}

function Start-ManagedProxy {
    if (Test-ProxyAlive) {
        $script:State.ProxyUp = $true
        return $true
    }
    if (-not (Test-Path $script:SwapExe)) {
        return $false
    }
    if (-not (Test-Path $script:LogDir)) {
        New-Item -ItemType Directory -Path $script:LogDir -Force | Out-Null
    }
    foreach ($lf in @($script:LogOut, $script:LogErr)) {
        if ((Test-Path $lf) -and ((Get-Item $lf).Length -gt 5MB)) {
            Move-Item -Path $lf -Destination "$lf.old" -Force -ErrorAction SilentlyContinue
        }
    }

    try {
        $proc = Start-Process -FilePath $script:SwapExe `
            -ArgumentList @("-config", $script:ConfigPath, "-listen", $script:ListenAddr, "-watch-config") `
            -WorkingDirectory $script:BaseDir `
            -WindowStyle Hidden `
            -RedirectStandardOutput $script:LogOut `
            -RedirectStandardError $script:LogErr `
            -PassThru
        if ($proc) {
            $script:State.ProxyPid = $proc.Id
            for ($i = 0; $i -lt 30; $i++) {
                Start-Sleep -Milliseconds 150
                if (Test-ProxyAlive) {
                    $script:State.ProxyUp = $true
                    return $true
                }
            }
        }
    } catch {}
    return (Test-ProxyAlive)
}

function Stop-ManagedProxy {
    # 1. Gracefully ask llama-swap to unload any running model first
    try {
        $req = [System.Net.WebRequest]::Create("$($script:BaseUrl)/api/models/unload")
        $req.Method = "POST"
        $req.Timeout = 8000
        $resp = $req.GetResponse()
        $resp.Close()
    } catch {}

    Start-Sleep -Milliseconds 600

    # 2. Kill our launched llama-swap process tree (or any llama-swap holding port 5000)
    $pidsToKill = New-Object System.Collections.Generic.HashSet[int]
    if ($script:State.ProxyPid -gt 0) { [void]$pidsToKill.Add([int]$script:State.ProxyPid) }

    try {
        $conns = Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue
        foreach ($c in $conns) {
            $p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
            if ($p -and $p.ProcessName -like "llama-swap*") {
                [void]$pidsToKill.Add([int]$p.Id)
            }
        }
    } catch {}

    foreach ($pidKill in $pidsToKill) {
        try {
            $psi = New-Object System.Diagnostics.ProcessStartInfo
            $psi.FileName = "taskkill.exe"
            $psi.Arguments = "/F /T /PID $pidKill"
            $psi.UseShellExecute = $false
            $psi.CreateNoWindow = $true
            $p = [System.Diagnostics.Process]::Start($psi)
            $p.WaitForExit(3000) | Out-Null
        } catch {}
    }
}

# --- Startup Shortcut Helper ---
function Test-AutoStartEnabled {
    return (Test-Path -LiteralPath $script:StartupLink)
}

function Set-AutoStart {
    param([bool]$Enable)
    if ($Enable) {
        $wsh = New-Object -ComObject WScript.Shell
        $sc = $wsh.CreateShortcut($script:StartupLink)
        $sc.TargetPath = "wscript.exe"
        $sc.Arguments = "`"$($script:VbsLauncher)`""
        $sc.WorkingDirectory = $script:BaseDir
        $sc.Description = "LocalLLM 自动开关托盘（默认不加载模型，0 显存待机）"
        $sc.Save()
    } else {
        if (Test-Path -LiteralPath $script:StartupLink) {
            Remove-Item -LiteralPath $script:StartupLink -Force -ErrorAction SilentlyContinue
        }
    }
}

# --- Build Tray UI ---
$script:Notify = New-Object System.Windows.Forms.NotifyIcon
$script:Notify.Icon = $script:Icons["idle"]
$script:Notify.Text = "LocalLLM：正在初始化..."
$script:Notify.Visible = $true

$menu = New-Object System.Windows.Forms.ContextMenuStrip
$menu.ShowImageMargin = $true

$miStatus = New-Object System.Windows.Forms.ToolStripMenuItem("状态：正在检测...")
$miStatus.Enabled = $false

$miRes = New-Object System.Windows.Forms.ToolStripMenuItem("显卡/内存：读取中...")
$miRes.Enabled = $false

$miLoad256k       = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：主力全能 (256K + 原生MTP · 进程内)")
$miLoadDFlash     = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：极速全能 (Unbound 4.22 · 256K + DFlash2 + 提案头v2)")
$miKfc350         = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：KFC v2 3.50 (256K + DFlash2)")
$miKfc450         = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：KFC v2 4.50 (256K + DFlash2 · 8槽高精度)")
$miKfc350Code     = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：KFC v2 3.50 代码档 (256K + DFlash2)")
$miKfc450Code     = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：KFC v2 4.50 代码档 (256K + DFlash2)")
$miKfcLora        = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：KFC v2 3.50 + LoRA (关闭磁盘缓存)")
$miLoadDFlashLite = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：省内存极速 (256K + DFlash2 + ColdPool · ~11G 内存)")
$miLoadLite       = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：极轻省内存 (128K + ColdPool · 仅 ~8.2G 内存)")
$miLoadEco        = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：双省游戏共存 (128K · ~6.5G 显存 / ~7.8G 内存)")
$miLoadMini       = New-Object System.Windows.Forms.ToolStripMenuItem("唤醒：双料极限省电 (128K · ~5.6G 显存 / ~5.5G 内存)")
$miUnload   = New-Object System.Windows.Forms.ToolStripMenuItem("一键卸载释放显存 (回到 0 占用待机)")

$miPause = New-Object System.Windows.Forms.ToolStripMenuItem("游戏免打扰：暂停自动唤醒")
$miPause.CheckOnClick = $false

$miSwapUI      = New-Object System.Windows.Forms.ToolStripMenuItem("打开控制台网页 (llama-swap UI)")
$miTabbyUI     = New-Object System.Windows.Forms.ToolStripMenuItem("打开聊天网页 (TabbyAPI WebUI)")
$miTabbyStatus = New-Object System.Windows.Forms.ToolStripMenuItem("打开当前档位监控页 (Tabby 状态页 · 未加载)")
$miTabbyStatus.Enabled = $false
$miOpenDir     = New-Object System.Windows.Forms.ToolStripMenuItem("打开本地模型目录 ($($script:BaseDir))")

$miAutoStart = New-Object System.Windows.Forms.ToolStripMenuItem("开机静默挂托盘（默认不加载模型）")
$miAutoStart.Checked = Test-AutoStartEnabled

$miExit = New-Object System.Windows.Forms.ToolStripMenuItem("彻底退出（释放显存并关闭后台代理）")

[void]$menu.Items.Add($miStatus)
[void]$menu.Items.Add($miRes)
[void]$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
[void]$menu.Items.Add($miLoad256k)
[void]$menu.Items.Add($miLoadDFlash)
[void]$menu.Items.Add($miKfc350)
[void]$menu.Items.Add($miKfc450)
# setup.ps1 preserves existing YAML. Only offer new IDs present in this installation.
function Test-ConfiguredModelId {
    param([string]$ModelId)
    if (-not (Test-Path -LiteralPath $script:ConfigPath -PathType Leaf)) { return $false }
    $pattern = '^\s+["'']?' + [regex]::Escape($ModelId) + '["'']?\s*:'
    return [bool](Select-String -LiteralPath $script:ConfigPath -Pattern $pattern -Quiet -Encoding UTF8)
}
if (Test-ConfiguredModelId "qwen4-dflash-kfc-code") { [void]$menu.Items.Add($miKfc350Code) }
if (Test-ConfiguredModelId "qwen4-dflash-kfc-450-code") { [void]$menu.Items.Add($miKfc450Code) }
[void]$menu.Items.Add($miKfcLora)
[void]$menu.Items.Add($miLoadDFlashLite)
[void]$menu.Items.Add($miLoadLite)
[void]$menu.Items.Add($miLoadEco)
[void]$menu.Items.Add($miLoadMini)
[void]$menu.Items.Add($miUnload)
[void]$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
[void]$menu.Items.Add($miPause)
[void]$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
[void]$menu.Items.Add($miSwapUI)
[void]$menu.Items.Add($miTabbyUI)
[void]$menu.Items.Add($miTabbyStatus)
[void]$menu.Items.Add($miOpenDir)
[void]$menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
[void]$menu.Items.Add($miAutoStart)
[void]$menu.Items.Add($miExit)

$script:Notify.ContextMenuStrip = $menu

# Hidden helper control for safe cross-thread UI Invoke
$script:Invoker = New-Object System.Windows.Forms.Control
$null = $script:Invoker.Handle

function Invoke-OnUI {
    param([scriptblock]$Block)
    if ($script:State.Exiting) { return }
    try {
        if ($script:Invoker.InvokeRequired) {
            $script:Invoker.BeginInvoke([Action]$Block) | Out-Null
        } else {
            & $Block
        }
    } catch {}
}

function Show-Balloon {
    param(
        [string]$Title,
        [string]$Message,
        [System.Windows.Forms.ToolTipIcon]$Icon = [System.Windows.Forms.ToolTipIcon]::Info
    )
    Invoke-OnUI {
        try {
            $script:Notify.BalloonTipTitle = $Title
            $script:Notify.BalloonTipText  = $Message
            $script:Notify.BalloonTipIcon  = $Icon
            $script:Notify.ShowBalloonTip(3000)
        } catch {}
    }
}

function Set-TrayTextSafe {
    param([string]$Text)
    if ($Text.Length -gt 62) {
        $Text = $Text.Substring(0, 61) + "…"
    }
    $script:Notify.Text = $Text
}

function Update-TrayVisuals {
    $st = $script:State
    $iconKey = "idle"
    $statusLine = ""
    $tipLine = ""

    if (-not $st.ProxyUp) {
        $iconKey = "offline"
        $statusLine = "状态：后台代理未运行"
        $tipLine = "LocalLLM：后台未运行"
    } elseif ($st.BusyAction) {
        $iconKey = "loading"
        $statusLine = "状态：$($st.BusyLabel)"
        $tipLine = "LocalLLM：$($st.BusyLabel)"
    } elseif ($st.RunningState -eq "loading") {
        $iconKey = "loading"
        $statusLine = "状态：正在加载 $($st.RunningModel)..."
        $tipLine = "LocalLLM：正在加载 $($st.RunningModel)"
    } elseif ($st.RunningState -eq "ready" -and $st.RunningModel) {
        $iconKey = "ready"
        $label = switch ($st.RunningModel) {
            "qwen4-256k" { "主力全能 256K+MTP" }
            "qwen4-dflash" { "Unbound 4.22 DFlash2" }
            "qwen4-dflash-kfc" { "KFC v2 3.50" }
            "qwen4-dflash-kfc-450" { "KFC v2 4.50" }
            "qwen4-dflash-kfc-code" { "KFC v2 3.50 代码档" }
            "qwen4-dflash-kfc-450-code" { "KFC v2 4.50 代码档" }
            "qwen4-dflash-kfc-lora" { "KFC v2 3.50 + LoRA" }
            "qwen4-dflash-lite" { "省内存代码 DFlash2+ColdPool" }
            "qwen4-lite" { "极轻省内存 128K+ColdPool" }
            "qwen4-eco" { "双省游戏共存 6.8G显存" }
            "qwen4-mini" { "双料极限省电 5.9G显存" }
            default { $st.RunningModel }
        }
        $statusLine = "状态：运行中 · $label（10分钟无对话自动卸载）"
        $tipLine = "LocalLLM：运行中 ($label)"
    } elseif ($st.Paused) {
        $iconKey = "paused"
        $statusLine = "状态：游戏免打扰已开启（不自动唤醒 · 0 显存）"
        $tipLine = "LocalLLM：免打扰已暂停"
    } else {
        $iconKey = "idle"
        $statusLine = "状态：待机休眠中（0 显存 · 发消息自动唤醒）"
        $tipLine = "LocalLLM：待机中 (0显存)"
    }

    if ($st.VramTotalMiB -gt 0) {
        $vUsed = [math]::Round($st.VramUsedMiB / 1024.0, 1)
        $vTot  = [math]::Round($st.VramTotalMiB / 1024.0, 1)
        $vFree = [math]::Round($st.VramFreeMiB / 1024.0, 1)
        $rFree = [math]::Round($st.RamFreeGiB, 1)
        $rTot  = [math]::Round($st.RamTotalGiB, 0)
        $miRes.Text = "显存：$vUsed / $vTot GB (余 $vFree GB) | 可用内存：$rFree / $rTot GB"
        $tipLine = "$tipLine`n显存 $vUsed/${vTot}G | 剩内存 ${rFree}G"
    } else {
        $rFree = [math]::Round($st.RamFreeGiB, 1)
        $miRes.Text = "可用内存：$rFree GB"
    }

    $miStatus.Text = $statusLine
    $script:Notify.Icon = $script:Icons[$iconKey]
    Set-TrayTextSafe $tipLine

    $miPause.Checked = [bool]$st.Paused
    $miAutoStart.Checked = Test-AutoStartEnabled

    $canAct = (-not $st.BusyAction) -and $st.ProxyUp
    $miLoad256k.Enabled       = $canAct -and ($st.RunningModel -ne "qwen4-256k")
    $miLoadDFlash.Enabled     = $canAct -and ($st.RunningModel -ne "qwen4-dflash")
    $miKfc350.Enabled         = $canAct -and ($st.RunningModel -ne "qwen4-dflash-kfc")
    $miKfc450.Enabled         = $canAct -and ($st.RunningModel -ne "qwen4-dflash-kfc-450")
    $miKfc350Code.Enabled     = $canAct -and ($st.RunningModel -ne "qwen4-dflash-kfc-code")
    $miKfc450Code.Enabled     = $canAct -and ($st.RunningModel -ne "qwen4-dflash-kfc-450-code")
    $miKfcLora.Enabled        = $canAct -and ($st.RunningModel -ne "qwen4-dflash-kfc-lora")
    $miLoadDFlashLite.Enabled = $canAct -and ($st.RunningModel -ne "qwen4-dflash-lite")
    $miLoadLite.Enabled       = $canAct -and ($st.RunningModel -ne "qwen4-lite")
    $miLoadEco.Enabled        = $canAct -and ($st.RunningModel -ne "qwen4-eco")
    $miLoadMini.Enabled       = $canAct -and ($st.RunningModel -ne "qwen4-mini")
    $miUnload.Enabled     = $canAct -and ($st.RunningModel -ne "")
    $miPause.Enabled    = $canAct

    # Tabby status page lives inside the TabbyAPI process (port changes per model)
    $statusReady = ($st.RunningState -eq "ready") -and [bool]$st.RunningProxy
    $miTabbyStatus.Enabled = $statusReady
    $miTabbyStatus.Text = if ($statusReady) { "打开当前档位监控页 (Tabby 状态页 · $($st.RunningModel))" } else { "打开当前档位监控页 (Tabby 状态页 · 模型未就绪)" }
}

# --- Async Background Action Runner (never blocks WinForms UI thread) ---
function Start-BgAction {
    param(
        [string]$BusyLabel,
        [scriptblock]$WorkScript,
        [object[]]$ArgumentList = @(),
        [scriptblock]$OnComplete = $null,
        [hashtable]$Context = @{}
    )
    if ($script:State.BusyAction) { return }
    $script:State.BusyAction = $true
    $script:State.BusyLabel  = $BusyLabel
    Update-TrayVisuals

    $ps = [powershell]::Create()
    [void]$ps.AddScript($WorkScript)
    foreach ($arg in $ArgumentList) {
        [void]$ps.AddArgument($arg)
    }

    $asyncResult = $ps.BeginInvoke()

    # Use a lightweight WinForms timer to collect completion on the UI thread cleanly
    # NOTE: do NOT use .GetNewClosure() here: inside a closure $script:State resolves to $null
    # (closure gets its own dynamic module scope), which caused the
    # "property 'BusyAction' cannot be found" .NET crash dialog. Pass per-call data via Tag instead.
    $watcher = New-Object System.Windows.Forms.Timer
    $watcher.Interval = 200
    $watcher.Tag = @{ Ps = $ps; Async = $asyncResult; OnComplete = $OnComplete; Context = $Context }
    $watcher.Add_Tick({
        param($sender, $e)
        $tag = $sender.Tag
        $ps = $tag.Ps
        $asyncResult = $tag.Async
        $OnComplete = $tag.OnComplete
        if ($asyncResult.IsCompleted) {
            $sender.Stop()
            $sender.Dispose()
            $res = $null
            $errMsg = ""
            try {
                $res = $ps.EndInvoke($asyncResult)
                if ($ps.Streams.Error.Count -gt 0) {
                    $errMsg = ($ps.Streams.Error | Select-Object -First 1).ToString()
                }
            } catch {
                $errMsg = $_.Exception.Message
            } finally {
                $ps.Dispose()
            }

            $script:State.BusyAction = $false
            $script:State.BusyLabel  = ""
            if ($OnComplete) {
                try { & $OnComplete $res $errMsg $tag.Context } catch {}
            }
            Trigger-StatusPoll
        }
    })
    $watcher.Start()
}

# --- Async Status Poll (every 3 seconds, zero UI freeze) ---
function Trigger-StatusPoll {
    if ($script:State.PollInFlight -or $script:State.Exiting) { return }
    $script:State.PollInFlight = $true

    $ps = [powershell]::Create()
    [void]$ps.AddScript({
        param($baseUrl)
        $out = @{
            ProxyUp      = $false
            RunningModel = ""
            RunningState = "idle"
            RunningProxy = ""
            VramUsedMiB  = -1
            VramTotalMiB = -1
            VramFreeMiB  = -1
        }
        try {
            $wc = New-Object System.Net.WebClient
            $wc.Encoding = [System.Text.Encoding]::UTF8
            $json = $wc.DownloadString("$baseUrl/running")
            $wc.Dispose()
            $out.ProxyUp = $true
            $obj = $json | ConvertFrom-Json
            if ($obj.running -and $obj.running.Count -gt 0) {
                $m = $obj.running[0]
                $out.RunningModel = [string]$m.model
                $out.RunningProxy = [string]$m.proxy
                $stStr = [string]$m.state
                if ($stStr -eq "ready") { $out.RunningState = "ready" }
                else { $out.RunningState = "loading" }
            }
        } catch {}

        try {
            $psi = New-Object System.Diagnostics.ProcessStartInfo
            $psi.FileName = "nvidia-smi.exe"
            $psi.Arguments = "--query-gpu=memory.used,memory.total,memory.free --format=csv,noheader,nounits"
            $psi.UseShellExecute = $false
            $psi.CreateNoWindow = $true
            $psi.RedirectStandardOutput = $true
            $p = [System.Diagnostics.Process]::Start($psi)
            $line = $p.StandardOutput.ReadLine()
            $p.WaitForExit(1500) | Out-Null
            if ($line) {
                $parts = $line.Split(",")
                if ($parts.Count -ge 3) {
                    $out.VramUsedMiB  = [int]($parts[0].Trim())
                    $out.VramTotalMiB = [int]($parts[1].Trim())
                    $out.VramFreeMiB  = [int]($parts[2].Trim())
                }
            }
        } catch {}
        return $out
    }).AddArgument($script:BaseUrl)

    $ar = $ps.BeginInvoke()
    $pollWaiter = New-Object System.Windows.Forms.Timer
    $pollWaiter.Interval = 150
    $pollWaiter.Tag = @{ Ps = $ps; Async = $ar }
    $pollWaiter.Add_Tick({
        param($sender, $e)
        $ps = $sender.Tag.Ps
        $ar = $sender.Tag.Async
        if ($ar.IsCompleted) {
            $sender.Stop()
            $sender.Dispose()
            try {
                $data = $ps.EndInvoke($ar) | Select-Object -First 1
                if ($data) {
                    $script:State.ProxyUp      = $data.ProxyUp
                    $script:State.RunningModel = $data.RunningModel
                    $script:State.RunningState = $data.RunningState
                    $script:State.RunningProxy = $data.RunningProxy
                    $script:State.VramUsedMiB  = $data.VramUsedMiB
                    $script:State.VramTotalMiB = $data.VramTotalMiB
                    $script:State.VramFreeMiB  = $data.VramFreeMiB
                }
            } catch {} finally {
                $ps.Dispose()
                $script:State.PollInFlight = $false
            }

            $u = 0.0; $f = 0.0; $t = 0.0
            [NativeWin32]::GetMemoryGiB([ref]$u, [ref]$f, [ref]$t)
            $script:State.RamUsedGiB  = $u
            $script:State.RamFreeGiB  = $f
            $script:State.RamTotalGiB = $t

            Update-TrayVisuals
        }
    })
    $pollWaiter.Start()
}

# --- Model Wakeup Action ---
function Invoke-WakeModel {
    param(
        [string]$ModelId,
        [string]$FriendlyName,
        [bool]$OpenChatWhenReady = $false
    )
    Show-Balloon -Title "正在唤醒本地模型" -Message "正在加载 $FriendlyName（约 25～35 秒），加载完会通知你～"

    Start-BgAction -BusyLabel "正在加载 $FriendlyName..." -ArgumentList @($script:BaseUrl, $ModelId) -WorkScript {
        param($baseUrl, $modelId)
        # Ensure proxy is resumed before waking
        try {
            $r = [System.Net.WebRequest]::Create("$baseUrl/api/models/resume")
            $r.Method = "POST"
            $r.Timeout = 3000
            $r.GetResponse().Close()
        } catch {}

        # Trigger zero-token model preload via /upstream/<model>/health
        $req = [System.Net.WebRequest]::Create("$baseUrl/upstream/$modelId/health")
        $req.Method = "GET"
        $req.Timeout = 190000
        $resp = $req.GetResponse()
        $code = [int]$resp.StatusCode
        $resp.Close()

        # Fetch actual upstream proxy URL for direct WebUI access
        $wc = New-Object System.Net.WebClient
        $wc.Encoding = [System.Text.Encoding]::UTF8
        $runningJson = $wc.DownloadString("$baseUrl/running")
        $wc.Dispose()
        $proxyUrl = ""
        $obj = $runningJson | ConvertFrom-Json
        if ($obj.running -and $obj.running.Count -gt 0) {
            $proxyUrl = [string]$obj.running[0].proxy
        }
        return @{ Ok = ($code -eq 200); ProxyUrl = $proxyUrl }
    } -Context @{ FriendlyName = $FriendlyName; OpenChatWhenReady = $OpenChatWhenReady } -OnComplete {
        param($res, $err, $ctx)
        $FriendlyName = $ctx.FriendlyName
        $OpenChatWhenReady = $ctx.OpenChatWhenReady
        $item = $res | Select-Object -First 1
        if ($item -and $item.Ok) {
            $script:State.Paused = $false
            Show-Balloon -Title "本地模型已就绪" -Message "$FriendlyName 已加载完毕！（10 分钟无对话自动释放）"
            if ($OpenChatWhenReady -and $item.ProxyUrl) {
                try { Start-Process "$($item.ProxyUrl)/ui/" } catch {}
            }
        } else {
            $msg = if ($err) { $err } else { "加载超时或资源不足，建议改试省显存保底档，或查看日志 $($script:LogErr)" }
            Show-Balloon -Title "唤醒失败" -Message $msg -Icon ([System.Windows.Forms.ToolTipIcon]::Warning)
        }
    }
}

# --- Wire Up Menu Events ---
$miLoad256k.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-256k" -FriendlyName "主力全能 (256K + 原生MTP)"
})

$miLoadDFlash.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-dflash" -FriendlyName "极速代码 (256K + DFlash2)"
})

$miKfc350.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-dflash-kfc" -FriendlyName "KFC v2 3.50"
})

$miKfc450.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-dflash-kfc-450" -FriendlyName "KFC v2 4.50"
})

$miKfc350Code.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-dflash-kfc-code" -FriendlyName "KFC v2 3.50 代码档"
})

$miKfc450Code.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-dflash-kfc-450-code" -FriendlyName "KFC v2 4.50 代码档"
})

$miKfcLora.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-dflash-kfc-lora" -FriendlyName "KFC v2 3.50 + LoRA"
})

$miLoadDFlashLite.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-dflash-lite" -FriendlyName "省内存代码 (256K + DFlash2 + ColdPool)"
})

$miLoadLite.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-lite" -FriendlyName "极轻省内存 (128K + ColdPool + MTP)"
})

$miLoadEco.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-eco" -FriendlyName "双省游戏共存 (128K · ~6.8G显存 / ~8.8G内存)"
})

$miLoadMini.Add_Click({
    Invoke-WakeModel -ModelId "qwen4-mini" -FriendlyName "双料极限省电 (128K · ~5.9G显存 / ~6.2G内存)"
})

$miUnload.Add_Click({
    Start-BgAction -BusyLabel "正在卸载释放显存..." -ArgumentList @($script:BaseUrl) -WorkScript {
        param($baseUrl)
        $req = [System.Net.WebRequest]::Create("$baseUrl/api/models/unload")
        $req.Method = "POST"
        $req.Timeout = 15000
        $resp = $req.GetResponse()
        $resp.Close()
        return $true
    } -OnComplete {
        param($res, $err)
        if (-not $err) {
            Show-Balloon -Title "已释放全部显存与内存" -Message "模型已彻底卸载，当前回到 0 显存待机状态。"
        } else {
            Show-Balloon -Title "卸载遇到问题" -Message $err -Icon ([System.Windows.Forms.ToolTipIcon]::Warning)
        }
    }
})

$miPause.Add_Click({
    $wantPause = -not $script:State.Paused
    $endpoint = if ($wantPause) { "pause" } else { "resume" }
    $label = if ($wantPause) { "正在开启游戏免打扰..." } else { "正在恢复自动按需唤醒..." }

    Start-BgAction -BusyLabel $label -ArgumentList @($script:BaseUrl, $endpoint) -WorkScript {
        param($baseUrl, $ep)
        $req = [System.Net.WebRequest]::Create("$baseUrl/api/models/$ep")
        $req.Method = "POST"
        $req.Timeout = 15000
        $resp = $req.GetResponse()
        $resp.Close()
        return $true
    } -Context @{ WantPause = $wantPause } -OnComplete {
        param($res, $err, $ctx)
        $wantPause = [bool]$ctx.WantPause
        if (-not $err) {
            $script:State.Paused = $wantPause
            if ($wantPause) {
                Show-Balloon -Title "游戏免打扰已开启" -Message "已卸载模型并拦截自动唤醒，安心打游戏吧！"
            } else {
                Show-Balloon -Title "已恢复自动唤醒" -Message "目前仍为 0 显存待机，收到对话请求时会自动唤醒。"
            }
        } else {
            Show-Balloon -Title "切换失败" -Message $err -Icon ([System.Windows.Forms.ToolTipIcon]::Warning)
        }
    }
})

$miSwapUI.Add_Click({
    try { Start-Process "$($script:BaseUrl)/ui/" } catch {}
})

$miTabbyUI.Add_Click({
    if ($script:State.RunningState -eq "ready" -and $script:State.RunningProxy) {
        try { Start-Process "$($script:State.RunningProxy)/ui/" } catch {}
    } elseif ($script:State.BusyAction -or $script:State.RunningState -eq "loading") {
        Show-Balloon -Title "请稍等片刻" -Message "模型正在加载中，就绪后再打开聊天页即可。"
    } else {
        $ans = [System.Windows.Forms.MessageBox]::Show(
            "当前模型处于 0 显存休眠待机状态。`r`n`r`n点 [是]：唤醒「主力全能 (256K + 原生MTP + 识图)」并自动打开聊天页`r`n点 [否]：唤醒「极轻省内存 (128K + ColdPool · ~8.2G 内存)」并自动打开聊天页`r`n点 [取消]：保持休眠不加载",
            "LocalLLM 开关",
            [System.Windows.Forms.MessageBoxButtons]::YesNoCancel,
            [System.Windows.Forms.MessageBoxIcon]::Question
        )
        if ($ans -eq [System.Windows.Forms.DialogResult]::Yes) {
            Invoke-WakeModel -ModelId "qwen4-256k" -FriendlyName "主力全能 (256K + 原生MTP + 识图)" -OpenChatWhenReady $true
        } elseif ($ans -eq [System.Windows.Forms.DialogResult]::No) {
            Invoke-WakeModel -ModelId "qwen4-lite" -FriendlyName "极轻省内存 (128K + ColdPool + MTP)" -OpenChatWhenReady $true
        }
    }
})

$miTabbyStatus.Add_Click({
    if ($script:State.RunningState -eq "ready" -and $script:State.RunningProxy) {
        try { Start-Process "$($script:State.RunningProxy)/ui/status.html" } catch {}
    } else {
        Show-Balloon -Title "模型未就绪" -Message "状态页由 TabbyAPI 进程提供，请先唤醒任一档位再打开。"
    }
})

$miOpenDir.Add_Click({
    try { Start-Process "explorer.exe" $script:BaseDir } catch {}
})

$miAutoStart.Add_Click({
    $next = -not (Test-AutoStartEnabled)
    try {
        Set-AutoStart -Enable $next
        $miAutoStart.Checked = Test-AutoStartEnabled
        if ($next) {
            Show-Balloon -Title "已开启开机静默挂托盘" -Message "下次开机将自动在右下角待机（默认不加载模型，0 显存占用）。"
        } else {
            Show-Balloon -Title "已取消开机自启" -Message "需要时双击「本地LLM开关」即可启动。"
        }
    } catch {
        Show-Balloon -Title "设置开机自启失败" -Message $_.Exception.Message -Icon ([System.Windows.Forms.ToolTipIcon]::Warning)
    }
})

$miExit.Add_Click({
    $script:State.Exiting = $true
    $script:PollTimer.Stop()
    $script:Notify.Visible = $false
    Stop-ManagedProxy
    [System.Windows.Forms.Application]::Exit()
})

$script:Notify.Add_DoubleClick({
    try { Start-Process "$($script:BaseUrl)/ui/" } catch {}
})

# --- Boot Proxy in Standby (0 VRAM, no model loaded) ---
$started = Start-ManagedProxy
$script:State.ProxyUp = $started

$u = 0.0; $f = 0.0; $t = 0.0
[NativeWin32]::GetMemoryGiB([ref]$u, [ref]$f, [ref]$t)
$script:State.RamUsedGiB  = $u
$script:State.RamFreeGiB  = $f
$script:State.RamTotalGiB = $t

Update-TrayVisuals
Trigger-StatusPoll

if ($started) {
    Show-Balloon -Title "LocalLLM 开关已就绪（默认待机）" -Message "当前 0 显存占用。发消息会自动唤醒，10 分钟无对话自动关闭；右键右下角图标可随时手动切换或释放。"
} else {
    Show-Balloon -Title "启动后台代理失败" -Message "未能启动 llama-swap，请检查 $($script:LogErr)" -Icon ([System.Windows.Forms.ToolTipIcon]::Error)
}

# --- Periodic Poll Timer (3 seconds) ---
$script:PollTimer = New-Object System.Windows.Forms.Timer
$script:PollTimer.Interval = 3000
$script:PollTimer.Add_Tick({ Trigger-StatusPoll })
$script:PollTimer.Start()

# --- Run WinForms Message Loop ---
try {
    [System.Windows.Forms.Application]::Run()
} finally {
    $script:State.Exiting = $true
    try { $script:PollTimer.Stop(); $script:PollTimer.Dispose() } catch {}
    try { $script:Notify.Visible = $false; $script:Notify.Dispose() } catch {}
    foreach ($ic in $script:Icons.Values) {
        try { $ic.Dispose() } catch {}
    }
    foreach ($h in $script:IconHandles) {
        try { [NativeWin32]::DestroyIcon($h) | Out-Null } catch {}
    }
    try { $mutex.ReleaseMutex(); $mutex.Dispose() } catch {}
}
