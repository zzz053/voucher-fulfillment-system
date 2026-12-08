param(
    [string]$Jdk = 'C:\Program Files\Eclipse Adoptium\jdk-8.0.392.8-hotspot',
    [string]$Maven = 'D:\tools\apache-maven-3.9.16\bin\mvn.cmd',
    [string]$Python = 'C:\Users\zjh\AppData\Local\Programs\Python\Python39\python.exe'
)
$ErrorActionPreference = 'Stop'
$workspace = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
Push-Location $workspace
try {
    $env:JAVA_HOME = $Jdk
    & $Maven -B -DskipTests package org.apache.maven.plugins:maven-dependency-plugin:3.1.2:copy-dependencies '-DincludeScope=test' '-DoutputDirectory=target/upgrade-libs'
    if ($LASTEXITCODE -ne 0) { throw 'Application build failed' }
    & $Python (Join-Path $PSScriptRoot 'capture_build.py')
    if ($LASTEXITCODE -ne 0) { throw 'Build fingerprint validation failed' }
} finally { Pop-Location }
