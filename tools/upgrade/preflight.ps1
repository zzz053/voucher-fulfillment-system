param(
  [string]$Docker = 'C:\Users\zjh\AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe',
  [string]$JMeter = 'D:\tools\apache-jmeter-5.6.3',
  [string]$JMeterJava = 'C:\Program Files\Eclipse Adoptium\jdk-17.0.16.8-hotspot\bin\java.exe'
)
$ErrorActionPreference = 'Stop'
if (!(Test-Path -LiteralPath $Docker)) { throw 'Docker CLI missing; pass -Docker' }
& $Docker version
if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop and wait for the engine' }
& $Docker compose version
if (!(Test-Path -LiteralPath (Join-Path $JMeter 'bin\ApacheJMeter.jar'))) { throw 'JMeter missing; pass -JMeter' }
& $JMeterJava -jar (Join-Path $JMeter 'bin\ApacheJMeter.jar') -v
if ($LASTEXITCODE -ne 0) { throw 'JMeter JVM preflight failed' }
Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
  Where-Object { $_.LocalPort -in 8080,8081,18081,18082,18083,18085 } |
  Select-Object LocalAddress,LocalPort,OwningProcess
Get-CimInstance Win32_OperatingSystem | Select-Object TotalVisibleMemorySize,FreePhysicalMemory
Write-Output 'Existing listeners are reported only. No process or data was removed.'
