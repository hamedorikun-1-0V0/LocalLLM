#requires -Version 5.1
# Fetch upstream ExLlamaV3 / TabbyAPI at the exact base commits, apply the patches,
# and render llama-swap.yaml + TabbyAPI config.yml for this folder.
# Safe to re-run: existing checkouts and rendered configs are left untouched.

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$src  = Join-Path $root "src"
New-Item -ItemType Directory -Force $src | Out-Null

$repos = @(
    @{ Name = "exllamav3"; Url = "https://github.com/turboderp-org/exllamav3.git"; Base = "e900f844f13616e818d686e6703232f64e9fdde9" },
    @{ Name = "tabbyAPI";  Url = "https://github.com/theroyallab/tabbyAPI.git";    Base = "5a9afb1620734c22aeb46af86cdd6642ea7fa970" }
)

foreach ($r in $repos) {
    $dir   = Join-Path $src $r.Name
    $patch = Join-Path $root ("patches\" + $r.Name + ".patch")
    if (Test-Path (Join-Path $dir ".git")) {
        Write-Host "[skip] $($r.Name) already exists at $dir" -ForegroundColor Yellow
        continue
    }
    Write-Host "[clone] $($r.Url)" -ForegroundColor Cyan
    git clone $r.Url $dir
    if ($LASTEXITCODE -ne 0) { throw "git clone failed: $($r.Url)" }
    git -C $dir -c advice.detachedHead=false checkout -b localllm $r.Base
    if ($LASTEXITCODE -ne 0) { throw "Base commit $($r.Base) not found in $($r.Name). Upstream history may have been rewritten." }
    Write-Host "[patch] $patch" -ForegroundColor Cyan
    git -C $dir apply --binary --whitespace=nowarn $patch
    if ($LASTEXITCODE -ne 0) { throw "git apply failed for $($r.Name)" }
}

# Render templates (D:\LocalLLM -> this folder). Existing files are not overwritten.
$rootYamlEsc = $root.Replace('\', '\\')
$renders = @(
    @{ From = "llama-swap.example.yaml";  To = (Join-Path $root "llama-swap.yaml") },
    @{ From = "tabby_config.example.yml"; To = (Join-Path $src "tabbyAPI\config.yml") }
)
foreach ($t in $renders) {
    if (Test-Path $t.To) {
        Write-Host "[skip] $($t.To) already exists" -ForegroundColor Yellow
        continue
    }
    $text = [IO.File]::ReadAllText((Join-Path $root $t.From), [Text.Encoding]::UTF8)
    $text = $text.Replace('D:\\LocalLLM', $rootYamlEsc).Replace('D:\LocalLLM', $root)
    [IO.File]::WriteAllText($t.To, $text, (New-Object Text.UTF8Encoding($false)))
    Write-Host "[write] $($t.To)" -ForegroundColor Green
}

foreach ($d in "models", "logs", "tmp", "kv_disk_cache", "expert_stats") {
    New-Item -ItemType Directory -Force (Join-Path $root $d) | Out-Null
}

Write-Host ""
Write-Host "Done. Next steps (see README.md):" -ForegroundColor Green
Write-Host "  1. Create .venv (Python 3.12) and install torch cu130 + TabbyAPI requirements"
Write-Host "  2. Run build_exllamav3.ps1 to compile the patched ExLlamaV3"
Write-Host "  3. Put models into .\models and edit llama-swap.yaml for your GPU/RAM"
Write-Host "  4. Double-click the .vbs launcher to start the tray"
