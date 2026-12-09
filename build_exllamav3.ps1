$ErrorActionPreference = "Stop"

# 1. Locate CUDA Toolkit (prefer 13.0 matching torch+cu130)
$cudaBase = "C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA"
if (!(Test-Path $cudaBase)) {
    throw "CUDA Toolkit not found under $cudaBase. Please finish installing CUDA 13.0 Toolkit first."
}
$cudaDir = Get-ChildItem $cudaBase -Directory | Sort-Object Name -Descending | Where-Object { $_.Name -like "v13.0*" } | Select-Object -First 1
if (-not $cudaDir) {
    $cudaDir = Get-ChildItem $cudaBase -Directory | Sort-Object Name -Descending | Select-Object -First 1
}
$cudaPath = $cudaDir.FullName
Write-Host "Using CUDA Toolkit: $cudaPath" -ForegroundColor Cyan

# 2. Locate VS 2022 vcvars64.bat
$vcvars = "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
if (!(Test-Path $vcvars)) {
    throw "VS 2022 vcvars64.bat not found at $vcvars"
}

# 3. Locate LLVM clang-cl.exe (PR #688: ~10x faster Windows CPU MoE)
#    Order: $env:CLANG_CL -> PATH -> Scoop -> official LLVM installer
$clangCl = $env:CLANG_CL
if (-not $clangCl) {
    $c = Get-Command clang-cl.exe -ErrorAction SilentlyContinue
    if ($c) { $clangCl = $c.Source }
}
foreach ($cand in @("$env:USERPROFILE\scoop\apps\llvm\current\bin\clang-cl.exe", "C:\Program Files\LLVM\bin\clang-cl.exe")) {
    if (-not $clangCl -and (Test-Path $cand)) { $clangCl = $cand }
}
if (-not $clangCl -or !(Test-Path $clangCl)) {
    throw "clang-cl.exe not found. Install LLVM (scoop install llvm) or set `$env:CLANG_CL."
}
Write-Host "Using clang-cl (PR #688): $clangCl" -ForegroundColor Cyan

# 4. Run build inside VS x64 Developer Command Prompt environment
$root = $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
$srcDir = Join-Path $root "src\exllamav3"
if (!(Test-Path $py)) { throw "Python venv not found: $py (run setup.ps1 first)" }
# The final link.exe call lists every object file by absolute path; Windows caps a command line at
# 32767 chars, so a long source path makes the link fail with "link.exe failed: None".
if ($srcDir.Length -gt 40) {
    Write-Warning "Source path is long ($($srcDir.Length) chars): $srcDir"
    Write-Warning "If linking fails with 'link.exe failed: None', move this folder to a short path (e.g. D:\LocalLLM) or use: subst X: `"$root`""
}
# Default to Ada (RTX 40xx). Override e.g. `$env:TORCH_CUDA_ARCH_LIST="8.6"` for RTX 30xx.
$arch = if ($env:TORCH_CUDA_ARCH_LIST) { $env:TORCH_CUDA_ARCH_LIST } else { "8.9" }

$cmdScript = @"
call "$vcvars"
if errorlevel 1 exit /b 1
set "CUDA_HOME=$cudaPath"
set "CUDA_PATH=$cudaPath"
set "PATH=$cudaPath\bin;$root\.venv\Scripts;%PATH%"
set "EXL3_MOE_CLANG_CL=$clangCl"
set "TORCH_CUDA_ARCH_LIST=$arch"
set "MAX_JOBS=6"
set "DISTUTILS_USE_SDK=1"
set "PYTHONUTF8=1"
set "EXLLAMA_VERBOSE=1"
cd /d "$srcDir"
echo === nvcc version ===
nvcc --version
echo === clang-cl version ===
"$clangCl" --version
echo === Building ExLlamaV3 (patched) ===
"$py" -m pip install --no-build-isolation --no-deps -v -e .
if errorlevel 1 exit /b 1
echo === Verifying import ===
"$py" -c "import importlib.metadata, torch, exllamav3, exllamav3_ext; print('OK! ExLlamaV3:', importlib.metadata.version('exllamav3'), 'Torch:', torch.__version__, 'GPU:', torch.cuda.get_device_name(0))"
"@

$tmpDir = Join-Path $root "tmp"
New-Item -ItemType Directory -Force $tmpDir | Out-Null
$tmpBat = Join-Path $tmpDir "run_build.bat"
Set-Content -Path $tmpBat -Value $cmdScript -Encoding ASCII
& cmd.exe /c $tmpBat
if ($LASTEXITCODE -ne 0) {
    throw "ExLlamaV3 build failed with exit code $LASTEXITCODE"
}
Write-Host "ExLlamaV3 build and verification completed successfully!" -ForegroundColor Green
