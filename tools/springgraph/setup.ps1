$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$upstream = Join-Path $projectRoot '.springgraph\upstream'
$gitMetadata = Join-Path $projectRoot '.springgraph\upstream-git'
$revision = 'f9b30577a4f735012326f715d6dc2a66f66e5404'
$env:SPRINGGRAPH_TELEMETRY = '0'
$env:SPRINGGRAPH_NO_GIT = '1'

if (-not (Test-Path -LiteralPath $upstream)) {
    New-Item -ItemType Directory -Path (Split-Path $upstream) -Force | Out-Null
    git clone https://github.com/jinglonglong/springgraph.git $upstream
    if ($LASTEXITCODE -ne 0) { throw 'SpringGraph clone failed' }
    git -C $upstream checkout --detach $revision
    if ($LASTEXITCODE -ne 0) { throw 'Pinned checkout failed' }
}
# The scanner deliberately includes embedded Git repositories, even ignored ones.
# Store this tool's Git metadata separately so it cannot enter the learning graph.
$embeddedGit = Join-Path $upstream '.git'
if (Test-Path -LiteralPath $embeddedGit) {
    if (Test-Path -LiteralPath $gitMetadata) { throw 'Duplicate upstream Git metadata' }
    Move-Item -LiteralPath $embeddedGit -Destination $gitMetadata
}
$actualRevision = git --git-dir=$gitMetadata --work-tree=$upstream rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $actualRevision -ne $revision) {
    throw "Expected SpringGraph revision $revision; found $actualRevision"
}

# Upstream has an unescaped backtick inside a TypeScript template string.
$instructionFile = Join-Path $upstream 'packages\springkg-mcp\src\server-instructions.ts'
$sourceText = [IO.File]::ReadAllText($instructionFile)
$brokenText = '/ `@FeignClient(name=...)` attribute.'
$fixedText = '/ \`@FeignClient(name=...)\` attribute.'
if ($sourceText.Contains($brokenText)) {
    [IO.File]::WriteAllText($instructionFile, $sourceText.Replace($brokenText, $fixedText), [Text.UTF8Encoding]::new($false))
} elseif (-not $sourceText.Contains($fixedText)) {
    throw 'SpringGraph syntax patch no longer matches the pinned source'
}

Push-Location $upstream
try {
    npm ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'SpringGraph dependency installation failed' }
    # The workspace packages import the monorepo root by its npm name.
    node -e "const fs=require('fs'),p=require('path');const target=p.resolve('.'),link=p.join(target,'node_modules','@jinglonglong','springgraph');if(!fs.existsSync(link))fs.symlinkSync(target,link,process.platform==='win32'?'junction':'dir');"
    if ($LASTEXITCODE -ne 0) { throw 'SpringGraph root package link failed' }
    npm run build
    if ($LASTEXITCODE -ne 0) { throw 'SpringGraph engine build failed' }
    # Build only the modules used by the seeder and four Spring MCP tools.
    # The optional runtime/config resolvers currently have upstream type errors.
    foreach ($module in @('springkg-shared', 'springkg-community', 'springkg-core', 'springkg-mcp')) {
        npm run build --workspace "packages/$module"
        if ($LASTEXITCODE -ne 0) { throw "SpringGraph $module build failed" }
    }
} finally {
    Pop-Location
}
Write-Host 'SpringGraph ready. Run: node tools/springgraph/run.mjs index'
