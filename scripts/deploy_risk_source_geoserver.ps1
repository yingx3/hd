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

$styles = @(
    @{ Style = 'risk_source_damming_assessment'; Layer = 'damming_assessment_601' },
    @{ Style = 'risk_source_predicted_damming_points'; Layer = 'predicted_damming_points_44' },
    @{ Style = 'risk_source_landslide_susceptibility'; Layer = 'landslide_susceptibility_5class' },
    @{ Style = 'risk_source_tectonic_fault_zoning'; Layer = 'tectonic_fault_zoning_4lvl' },
    @{ Style = 'risk_source_hidden_landslide_outline'; Layer = 'hidden_damming_landslides_lines_7' },
    @{ Style = 'risk_source_hidden_debris_flow_outline'; Layer = 'hidden_damming_debris_flows_lines_2' }
)

foreach ($item in $styles) {
    $name = $item.Style
    $sldPath = Join-Path $styleDir "$name.sld"
    if (-not (Test-Path -LiteralPath $sldPath)) {
        throw "SLD file not found: $sldPath"
    }

    $styleUrl = "$GeoServerUrl/rest/styles/$name"
    $exists = $true
    try {
        Invoke-WebRequest -UseBasicParsing -Uri $styleUrl -Headers $headers -TimeoutSec 30 | Out-Null
    } catch {
        if ($_.Exception.Response.StatusCode.value__ -eq 404) {
            $exists = $false
        } else {
            throw
        }
    }

    if (-not $exists) {
        $metadata = "<style><name>$name</name><filename>$name.sld</filename></style>"
        Invoke-WebRequest -UseBasicParsing -Method Post -Uri "$GeoServerUrl/rest/styles" `
            -Headers $headers -ContentType 'application/xml' `
            -Body ([Text.Encoding]::UTF8.GetBytes($metadata)) -TimeoutSec 30 | Out-Null
    }

    Invoke-WebRequest -UseBasicParsing -Method Put -Uri $styleUrl `
        -Headers $headers -ContentType 'application/vnd.ogc.sld+xml' `
        -Body ([IO.File]::ReadAllBytes($sldPath)) -TimeoutSec 30 | Out-Null

    $layerBody = "<layer><defaultStyle><name>$name</name></defaultStyle></layer>"
    Invoke-WebRequest -UseBasicParsing -Method Put -Uri "$GeoServerUrl/rest/layers/${Workspace}:$($item.Layer)" `
        -Headers $headers -ContentType 'application/xml' `
        -Body ([Text.Encoding]::UTF8.GetBytes($layerBody)) -TimeoutSec 30 | Out-Null

    Write-Host "[OK] ${Workspace}:$($item.Layer) -> $name"
}