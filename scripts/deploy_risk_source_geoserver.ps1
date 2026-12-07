param(
    [string]$GeoServerUrl = 'http://localhost:8090/geoserver',
    [string]$Workspace = 'ZHLXT_RISK',
    [string]$User = 'admin',
    [string]$Password = 'geoserver'
)

$ErrorActionPreference = 'Stop'
$auth = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${User}:${Password}"))
$headers = @{ Authorization = "Basic $auth" }
$styleDir = Join-Path $PSScriptRoot '..\deploy\geoserver\risk_source_styles'
$styles = Import-Csv -LiteralPath (Join-Path $styleDir 'manifest.csv')
$styleIndex = (Invoke-RestMethod -Uri "$GeoServerUrl/rest/styles.json" -Headers $headers -TimeoutSec 30).styles.style
$existingStyles = [System.Collections.Generic.HashSet[string]]::new([string[]]@($styleIndex | ForEach-Object { $_.name }))

foreach ($item in $styles) {
    $name = $item.Style
    $sldPath = Join-Path $styleDir "$name.sld"
    if (-not (Test-Path -LiteralPath $sldPath)) {
        throw "SLD file not found: $sldPath"
    }

    if (-not $existingStyles.Contains($name)) {
        $metadata = "<style><name>$name</name><filename>$name.sld</filename></style>"
        $postResult = Invoke-WebRequest -SkipHttpErrorCheck -UseBasicParsing -Method Post -Uri "$GeoServerUrl/rest/styles" `
            -Headers $headers -ContentType 'application/xml' `
            -Body ([Text.Encoding]::UTF8.GetBytes($metadata)) -TimeoutSec 30
        if ($postResult.StatusCode -notin 200, 201) {
            throw "Create style failed ($($postResult.StatusCode)): $name"
        }
        [void]$existingStyles.Add($name)
    }

    $sldBytes = [IO.File]::ReadAllBytes($sldPath)
    $putResult = Invoke-WebRequest -SkipHttpErrorCheck -UseBasicParsing -Method Put -Uri "$GeoServerUrl/rest/styles/$name" `
        -Headers $headers -ContentType 'application/vnd.ogc.sld+xml' -Body $sldBytes -TimeoutSec 30
    if ($putResult.StatusCode -notin 200, 201) {
        throw "Upload style failed ($($putResult.StatusCode)): $name"
    }

    $layerBody = "<layer><defaultStyle><name>$name</name></defaultStyle></layer>"
    $layerResult = Invoke-WebRequest -SkipHttpErrorCheck -UseBasicParsing -Method Put `
        -Uri "$GeoServerUrl/rest/layers/${Workspace}:$($item.Layer)" `
        -Headers $headers -ContentType 'application/xml' `
        -Body ([Text.Encoding]::UTF8.GetBytes($layerBody)) -TimeoutSec 30
    if ($layerResult.StatusCode -notin 200, 201) {
        throw "Assign style failed ($($layerResult.StatusCode)): $($item.Layer)"
    }

    Write-Host "[OK] ${Workspace}:$($item.Layer) -> $name"
}