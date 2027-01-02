#requires -Version 5.1
# Install the exact sources in versions.json from the forks, or reconstruct them
# from the official bases with -Source Patch. Existing installations are preserved.
param(
    [ValidateSet("Auto","Bundle","Fork","Patch")] [string]$Source = "Auto",
    [string]$ModelsPath,
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$src  = Join-Path $root "src"
if ($ModelsPath) {
    $weights = Get-Item -LiteralPath $ModelsPath -ErrorAction Stop
    if (!$weights.PSIsContainer -or $weights.PSProvider.Name -ne "FileSystem") {
        throw "ModelsPath must be an existing model directory"
    }
    $ModelsPath = $weights.FullName
}
$lock = [IO.File]::ReadAllText((Join-Path $root "versions.json")) | ConvertFrom-Json
if ($lock.schema -ne 1) { throw "Unsupported versions.json schema" }
# Candidate branches can be local. Rebuild their trees without unpublished Git refs.
if ($Source -eq "Auto") {
    if ($lock.channel -ne "candidate") { $Source = "Fork" }
    elseif ((Test-Path -LiteralPath (Join-Path $root "dist\exllamav3.bundle")) -or
            (Test-Path -LiteralPath (Join-Path $root "dist\tabbyAPI.bundle"))) { $Source = "Bundle" }
    else { $Source = "Patch" }
}
$names = @("exllamav3","tabbyAPI")

function Invoke-SourceGit {
    param([string]$Repo, [string[]]$GitArgs)
    $output = & git -C $Repo @GitArgs
    if ($LASTEXITCODE -ne 0) { throw "git $($GitArgs[0]) failed in $Repo" }
    return $output
}

function Get-SourceDigest {
    param([string]$Path)
    $hasher = [Security.Cryptography.SHA256]::Create()
    try {
        $file = [IO.File]::OpenRead($Path)
        try { return [BitConverter]::ToString($hasher.ComputeHash($file)).Replace("-","").ToLowerInvariant() }
        finally { $file.Dispose() }
    } finally { $hasher.Dispose() }
}

function Test-SourceLock {
    param([string]$Repo, $Record)
    $head = Invoke-SourceGit $Repo @("rev-parse","HEAD")
    if ($head -ne $Record.revision -and $head -ne $Record.base) {
        throw "Unexpected commit $head in $Repo"
    }
    $tree = Invoke-SourceGit $Repo @("write-tree")
    if ($tree -ne $Record.tree) { throw "Unexpected source tree $tree in $Repo" }
    Invoke-SourceGit $Repo @("diff","--quiet","--no-ext-diff","--")
    if ($head -eq $Record.revision) {
        Invoke-SourceGit $Repo @("diff","--cached","--quiet","--no-ext-diff","HEAD","--")
    }
    Write-Host "[verified] $Repo $tree" -ForegroundColor Green
}

if ($Source -eq "Bundle") {
    if ($lock.channel -ne "candidate") { throw "Expected a candidate manifest" }
    $wheels = @($lock.assets | Where-Object { $_.name -match '^exllamav3-[a-zA-Z0-9+._-]+-cp312-cp312-win_amd64\.whl$' })
    if ($wheels.Count -ne 1) { throw "Expected exactly one Windows wheel" }
    # Validate the entire kit before creating either checkout.
    foreach ($fileName in @("exllamav3.bundle","tabbyAPI.bundle",$wheels[0].name)) {
        $asset = @($lock.assets | Where-Object { $_.name -ceq $fileName })
        $path = Join-Path $root ("dist\" + $fileName)
        if ($asset.Count -ne 1 -or !(Test-Path -LiteralPath $path -PathType Leaf) -or
            (Get-Item -LiteralPath $path).Length -ne $asset[0].bytes -or
            (Get-SourceDigest $path) -ne $asset[0].sha256) {
            throw "Missing or damaged candidate file: $fileName"
        }
    }
}
foreach ($name in $names) {
    $r = $lock.sources.$name
    foreach ($id in @($r.revision,$r.base,$r.tree)) {
        if ($id -notmatch '^[0-9a-f]{40}$') { throw "Invalid pinned commit or tree for $name" }
    }
    if ($r.branch -notmatch '^[a-zA-Z0-9][a-zA-Z0-9._/-]*$' -or
        ($r.tag -and $r.tag -notmatch '^localllm-v[0-9.]+$')) { throw "Invalid source ref for $name" }
    if ($r.patch -ne "patches/$name.patch") { throw "Invalid patch path for $name" }
    if ($Source -ne "Fork" -or $CheckOnly) {
        $patch = Join-Path $root $r.patch
        if ((Get-SourceDigest $patch) -ne $r.patch_sha256) {
            throw "Patch digest mismatch for $name"
        }
    }
}
if (!$CheckOnly) { New-Item -ItemType Directory -Force $src | Out-Null }
foreach ($name in $names) {
    $r = $lock.sources.$name
    $dir = Join-Path $src $name
    if ($CheckOnly) {
        Test-SourceLock $dir $r
        continue
    }
    if (Test-Path -LiteralPath (Join-Path $dir ".git")) {
        Write-Host "[skip] $name checkout preserved. Use -CheckOnly to verify it." -ForegroundColor Yellow
        continue
    }
    if (Test-Path -LiteralPath $dir) { throw "Refusing to replace $dir" }
    $stage = Join-Path $src (".stage-" + $name + "-" + [guid]::NewGuid().ToString("N").Substring(0,8))
    foreach ($remote in @($r.fork, $r.upstream)) {
        if ($remote -notmatch '^https://github\.com/[\w.-]+/[\w.-]+\.git$') { throw "Unexpected source URL" }
    }
    $aliasName = if ($Source -eq "Bundle") { "bundle" } elseif ($Source -eq "Fork") { "fork" } else { "origin" }
    $url = if ($Source -eq "Bundle") { Join-Path $root "dist\$name.bundle" }
           elseif ($Source -eq "Fork") { $r.fork } else { $r.upstream }
    Write-Host "[clone] $url" -ForegroundColor Cyan
    Invoke-SourceGit $root @("clone","--quiet","--no-checkout","--no-recurse-submodules","--origin",$aliasName,
                             "-c","core.autocrlf=false","--",$url,$stage)
    if ($Source -eq "Bundle") {
        Invoke-SourceGit $stage @("merge-base","--is-ancestor",$r.base,$r.revision)
        $bundleTip = Invoke-SourceGit $stage @("rev-parse",("refs/remotes/bundle/" + $r.branch))
        if ($bundleTip -ne $r.revision -or $r.branch -ne ("release/v" + $lock.version)) {
            throw "Candidate source mismatch for $name"
        }
        Invoke-SourceGit $stage @("checkout","-q","--no-track","-b",$r.branch,$r.revision)
        Invoke-SourceGit $stage @("remote","add","origin",$r.upstream)
        Invoke-SourceGit $stage @("remote","add","fork",$r.fork)
    } elseif ($Source -eq "Fork") {
        Invoke-SourceGit $stage @("remote","add","origin",$r.upstream)
        if ($r.tag) {
            $tagCommit = Invoke-SourceGit $stage @("rev-parse",("refs/tags/" + $r.tag + "^{commit}"))
            if ($tagCommit -ne $r.revision) { throw "Source tag moved for $name" }
        }
        Invoke-SourceGit $stage @("merge-base","--is-ancestor",$r.base,$r.revision)
        Invoke-SourceGit $stage @("merge-base","--is-ancestor",$r.revision,("refs/remotes/fork/" + $r.branch))
        Invoke-SourceGit $stage @("checkout","-q","-B",$r.branch,$r.revision)
        Invoke-SourceGit $stage @("branch","--set-upstream-to",("fork/" + $r.branch),$r.branch)
    } else {
        Invoke-SourceGit $stage @("checkout","-q","-b","localllm",$r.base)
        Invoke-SourceGit $stage @("apply","--index","--binary","--whitespace=nowarn",(Join-Path $root $r.patch))
    }
    Test-SourceLock $stage $r
    # The verified staging directory is a sibling on the same volume. Never
    # overwrite a checkout if another process created it in the meantime.
    if ([IO.Path]::GetDirectoryName($stage) -ne $src -or [IO.Path]::GetDirectoryName($dir) -ne $src) {
        throw "Install paths are outside src"
    }
    [IO.Directory]::Move($stage,$dir)
}
if ($CheckOnly) { return }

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
    if ($ModelsPath) {
        # Render only the three weight locations. Runtime data stays in this checkout.
        $defaultModels = Join-Path $root "models"
        if ($t.From -eq "llama-swap.example.yaml") {
            $argPath = if ($ModelsPath -match '\s') { '"' + $ModelsPath + '"' } else { $ModelsPath }
            $text = $text.Replace("--draft-model-dir $defaultModels", "--draft-model-dir $argPath")
            $text = $text.Replace($defaultModels.Replace('\','\\') + '\\', $ModelsPath.TrimEnd('\').Replace('\','\\') + '\\')
        } else {
            $modelScalar = ConvertTo-Json -InputObject $ModelsPath -Compress
            $text = $text.Replace("model_dir: $defaultModels", "model_dir: $modelScalar")
        }
    }
    [IO.File]::WriteAllText($t.To, $text, (New-Object Text.UTF8Encoding($false)))
    Write-Host "[write] $($t.To)" -ForegroundColor Green
}

foreach ($d in "models", "logs", "tmp", "kv_disk_cache", "expert_stats") {
    New-Item -ItemType Directory -Force (Join-Path $root $d) | Out-Null
}

Write-Host ""
Write-Host "Done. Next steps (see README.md):" -ForegroundColor Green
Write-Host "  1. Create .venv (Python 3.12) and install torch cu130 + TabbyAPI requirements"
Write-Host "  2. Install the matching wheel or compile with build_exllamav3.ps1"
Write-Host "  3. Put models into .\models and edit llama-swap.yaml for your GPU/RAM"
Write-Host "  4. Double-click the .vbs launcher to start the tray"
