# .\modeling.ps1 .\examples [-JDK <JDK 7>]
param(
    [Parameter(Position=0, Mandatory=$true)][string[]]$ModelJava,
    [string]$JDK
)
$ErrorActionPreference = "Stop"
$ROOT = $PSScriptRoot
$candidates = @($JDK)
if (!$JDK) {
    $candidates = @($env:JAVA_HOME)
    foreach ($cmd in Get-Command javac.exe -All -ErrorAction SilentlyContinue) {
        $candidates += Split-Path (Split-Path $cmd.Source)
    }
}
function Get-JavaVersion([string]$java) {
    # Windows PowerShell 5 treats java -version stderr as an error.
    $ErrorActionPreference = 'Continue'
    & $java -version 2>&1 | Out-String
}
$JDK = $null
foreach ($homeDir in $candidates) {
    if (!$homeDir) { continue }
    if ((Test-Path -LiteralPath "$homeDir\bin\javac.exe") -and
        (Test-Path -LiteralPath "$homeDir\bin\java.exe") -and
        (Test-Path -LiteralPath "$homeDir/lib/tools.jar") -and
        ((Get-JavaVersion "$homeDir/bin/java.exe") -match 'version "1[.]7[.]')) {
        $JDK = $homeDir
        break
    }
}
if (!$JDK) { throw '未找到完整 JDK 7。请安装 64 位 JDK 7，设置 JAVA_HOME 或使用 -JDK 指定安装目录。' }
# ---------- 收集待处理模型 ----------
function Get-ModelJavaFiles([string] $dir) {
    @(Get-ChildItem (Join-Path $dir "*.java") -File -ErrorAction SilentlyContinue |
        Where-Object { -not $_.BaseName.StartsWith("_") })
}

function Resolve-ModelArg([string] $m) {
    $cands = @()
    if ([IO.Path]::IsPathRooted($m)) {
        $cands += $m
    } else {
        $cands += (Join-Path (Get-Location) $m)
        $cands += (Join-Path $ROOT $m)
    }
    $hit = $cands | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $hit) {
        $alt = [IO.Path]::GetFileName($m)
        if ($alt.StartsWith("_")) {
            $alt = $alt.Substring(1)
            foreach ($base in @((Get-Location).Path, $ROOT, (Join-Path $ROOT "examples"))) {
                $t = Join-Path $base $alt
                if (Test-Path $t) { $hit = $t; break }
            }
        }
    }
    if (-not $hit) { throw "找不到模型或目录: $m（模型请单独存放，传入绝对/相对路径）" }
    $item = Get-Item $hit
    if ($item.PSIsContainer) {
        $list = Get-ModelJavaFiles $item.FullName
        if (-not $list) { throw "目录下没有手写 *.java: $($item.FullName)" }
        return $list
    }
    return @($item)
}

$files = @()
foreach ($m in $ModelJava) {
    $files += Resolve-ModelArg $m
}
$files = @($files | Sort-Object FullName -Unique)
if (-not $files) { throw "没有待处理模型。用法: .\modeling.ps1 <模型目录或.java>" }

$id = [guid]::NewGuid().ToString('N')
$WT = Join-Path $ROOT "work-$id"
$save = @{}
foreach ($k in 'JAVA_HOME','WT_HOME','Path','ANT_HOME','CLASSPATH','ANT_ARGS','ANT_OPTS','JAVA_TOOL_OPTIONS') {
    $save[$k]=[Environment]::GetEnvironmentVariable($k)
}
$out = Join-Path $ROOT "output"
if (Test-Path $out) { $out = Join-Path $ROOT "output-$id" }
try {
    if (!(Test-Path -LiteralPath "$ROOT\runtime" -PathType Container)) { throw "缺少运行时目录: $ROOT\runtime" }
    New-Item -ItemType Directory -Force -Path $WT | Out-Null
    Get-ChildItem -LiteralPath "$ROOT\runtime" -Force | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $WT -Recurse -Force
    }
    foreach ($d in 'src','src_gen','lib','db\sql3','codebase\WEB-INF\lib','buildlogs','logs') {
        New-Item -ItemType Directory -Force "$WT\$d" | Out-Null
    }
    $env:JAVA_HOME=(Resolve-Path $JDK).Path
    $env:WT_HOME=$WT
    $env:ANT_HOME="$WT\ant"
    $env:Path="$env:JAVA_HOME\bin;$WT\ant\bin;$env:Path"
    $env:CLASSPATH=$null
    $env:ANT_ARGS=$null
    $env:ANT_OPTS='-Dfile.encoding=UTF-8'
    $env:JAVA_TOOL_OPTIONS=$null
    $models=foreach ($f in $files) {
        $text=Get-Content -LiteralPath $f.FullName -Raw -Encoding UTF8
        if ($f.Name -cnotmatch '^[a-zA-Z][\w]*\.java$' -or $text -cnotmatch '(?m)^\s*package\s+([a-zA-Z_]\w*(?:\.\w+)*)\s*;') {throw "Invalid model: $f"}
        $pkg=$Matches[1]
        $rel=$pkg.Replace('.','/')
        $null=New-Item -ItemType Directory -Force "$WT/src/$rel","$WT/src_gen/$rel","$WT/db/sql3/$rel"
        $dest="$WT/src/$rel/$($f.Name)"
        if(Test-Path $dest){throw "Duplicate model: $dest"}
        Copy-Item -LiteralPath $f.FullName -Destination $dest
        [pscustomobject]@{Pkg=$pkg; Rel=$rel; Name=$f.BaseName}
    }
    Push-Location $WT
    try {
        & "$WT\ant\bin\ant.bat" -nouserlib -f bin/tools.xml class "-Dclass.includes=**/*.java" "-Dclass.encoding=UTF-8" "-Dclass.source_ver=1.7" "-Dclass.target_ver=1.7"
        if ($LASTEXITCODE) {throw 'Ant class failed'}
        foreach ($pkg in ($models.Pkg | Sort-Object -Unique)) {
            & "$WT\ant\bin\ant.bat" -nouserlib -f bin/tools.xml sql_script "-Dlog.dir=logs" "-Dgen.input=$pkg.*"
            if ($LASTEXITCODE) {throw "SQL generation failed: $pkg"}
        }
    } finally {Pop-Location}
    foreach ($m in $models) {
        $r=$m.Rel; $n=$m.Name
        $src = Get-Content -LiteralPath "$WT/src/$r/$n.java" -Raw -Encoding UTF8
        # 非持久化模型和抽象基类不要求独立建表，跳过 DDL 校验
        $unpersistable = $src -match '@GenAsUnPersistable\b'
        foreach ($file in "src_gen/$r/_$n.java","codebase/$r/$n.ClassInfo.ser","codebase/$r/$n.class","codebase/$r/_$n.class") {
            if (!(Test-Path "$WT/$file") -or !(Get-Item "$WT/$file").Length) {throw "Missing or empty: $file"}
        }
        $abstract = $src -cmatch "(?m)^\s*(?:public\s+)?abstract\s+class\s+$n\b"
        if (!$unpersistable -and !$abstract) {
            $ddl = "db/sql3/$r/create_${n}_Table.sql"
            if (!(Test-Path "$WT/$ddl") -or !(Get-Item "$WT/$ddl").Length) {throw "Missing or empty: $ddl"}
            if (!(Select-String -LiteralPath "$WT/$ddl" -Pattern 'CREATE\s+TABLE' -Quiet)) {throw "Invalid DDL: $n"}
        }
    }
    $copiedPackages = New-Object "System.Collections.Generic.HashSet[string]"
    foreach ($m in $models) {
        $r=$m.Rel; $n=$m.Name
        $patterns = @("src/$r/$n.java","src_gen/$r/_$n.java","codebase/$r/$n.class","codebase/$r/_$n.class","codebase/$r/$n.ClassInfo.ser","codebase/$r/$n`$*.class","codebase/$r/_$n`$*.class")
        if ($copiedPackages.Add($r)) { $patterns += "db/sql3/$r/*.sql" }
        foreach ($pat in $patterns) {
            foreach ($file in (Get-ChildItem "$WT/$pat" -File)) {
                if ($file.Extension -eq '.class') {
                    $stream = $file.OpenRead()
                    try {
                        $header = New-Object byte[] 8
                        if ($stream.Read($header, 0, 8) -ne 8 -or
                            [BitConverter]::ToString($header) -ne 'CA-FE-BA-BE-00-00-00-33') {
                            throw "Expected Java 7 class (51.0): $($file.Name)"
                        }
                    } finally { $stream.Dispose() }
                }
                $target=Join-Path "$WT/output" ($file.FullName.Substring($WT.Length+1))
                $null=New-Item -ItemType Directory -Force (Split-Path $target)
                Copy-Item -LiteralPath $file.FullName -Destination $target -Force
            }
        }
    }
    [IO.Directory]::Move("$WT/output", $out)
    Write-Host "OK -> $out"
} finally {
    foreach($k in $save.Keys){[Environment]::SetEnvironmentVariable($k,$save[$k])}
    if ((Test-Path -LiteralPath $WT) -and (Resolve-Path -LiteralPath $WT).Path -eq "$ROOT\work-$id") {
        Remove-Item -LiteralPath $WT -Recurse -Force
    }
}
