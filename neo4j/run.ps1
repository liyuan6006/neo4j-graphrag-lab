<#
.SYNOPSIS
Run Cypher files against the Neo4j container with cypher-shell.

.EXAMPLE
.\run.ps1                      # runs schema.cypher, then data.cypher
.\run.ps1 -Reset               # deletes all nodes first, then runs both
.\run.ps1 queries.cypher       # runs only the files you name
#>
param(
    [string[]]$Files = @("schema.cypher", "data.cypher"),
    [switch]$Reset,
    [string]$Container = "graphrag-neo4j"
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$line = Get-Content .env | Select-String '^NEO4J_PASSWORD='
if (-not $line) { throw "NEO4J_PASSWORD is missing from .env" }
$password = ($line.Line -split '=', 2)[1].Trim()

function Invoke-CypherShell([string[]]$ShellArgs) {
    docker exec $Container cypher-shell -u neo4j -p $password --format plain @ShellArgs
    if ($LASTEXITCODE -ne 0) { throw "cypher-shell failed (exit code $LASTEXITCODE)" }
}

if ($Reset) {
    Write-Host "== Deleting all nodes and relationships" -ForegroundColor Yellow
    Invoke-CypherShell @("MATCH (n) DETACH DELETE n")
}

foreach ($file in $Files) {
    if (-not (Test-Path $file)) { throw "File not found: $file" }
    Write-Host "== Running $file" -ForegroundColor Cyan
    $target = "/tmp/" + (Split-Path $file -Leaf)
    docker cp $file "${Container}:$target" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not copy $file into $Container" }
    Invoke-CypherShell @("-f", $target)
}

Write-Host "== Done" -ForegroundColor Green
