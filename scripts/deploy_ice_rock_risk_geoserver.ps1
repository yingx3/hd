param(
    [string]$SourceRoot = 'E:\Projects\ZHLXT\算法\冰岩崩滑坡四步判识模型_平台交付包_202612\01_平台接入成果_EPSG4326',
    [string]$GeoServerDataRoot = 'E:\softwares\GeoServer\data',
    [string]$GeoServerUrl = 'http://127.0.0.1:8090/geoserver',
    [string]$Workspace = 'ZHLXT_RISK',
    [string]$User = 'admin',
    [string]$Password = 'geoserver'
)

$ErrorActionPreference = 'Stop'
$repoRoot = Resolve-Path (Join-Path $PSScriptRoot '..')
$layersCsv = Join-Path $repoRoot 'deploy\geoserver\ice_rock_risk_layers.csv'
$styleDir = Join-Path $repoRoot 'deploy\geoserver\ice_rock_risk_styles'
$styleManifest = Join-Path $styleDir 'manifest.csv'

if (-not (Test-Path -LiteralPath $SourceRoot)) { throw "SourceRoot not found: $SourceRoot" }
if (-not (Test-Path -LiteralPath $GeoServerDataRoot)) { throw "GeoServer data root not found: $GeoServerDataRoot" }
if (-not (Test-Path -LiteralPath $layersCsv)) { throw "Layer manifest not found: $layersCsv" }
if (-not (Test-Path -LiteralPath $styleManifest)) { throw "Style manifest not found: $styleManifest" }

$layers = Import-Csv -LiteralPath $layersCsv
if ($layers.Count -ne 17) { throw "Expected 17 layers, found $($layers.Count)" }

$resolvedDataRoot = [IO.Path]::GetFullPath($GeoServerDataRoot).TrimEnd('\')
$workspaceDataDir = [IO.Path]::GetFullPath((Join-Path $resolvedDataRoot $Workspace))
if (-not $workspaceDataDir.StartsWith($resolvedDataRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw "Workspace data directory escaped GeoServer data root: $workspaceDataDir"
}
if (-not (Test-Path -LiteralPath $workspaceDataDir)) {
    throw "Workspace data directory not found: $workspaceDataDir"
}

$auth = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${User}:${Password}"))
$headers = @{ Authorization = "Basic $auth" }
$utf8 = [Text.UTF8Encoding]::new($false)

function Invoke-GeoServerRest {
    param(
        [Parameter(Mandatory)] [string]$Method,
        [Parameter(Mandatory)] [string]$Path,
        [byte[]]$Body,
        [string]$ContentType = 'application/json'
    )
    $parameters = @{
        Method = $Method
        Uri = "$GeoServerUrl$Path"
        Headers = $headers
        TimeoutSec = 180
        SkipHttpErrorCheck = $true
        UseBasicParsing = $true
    }
    if ($null -ne $Body) {
        $parameters.Body = $Body
        $parameters.ContentType = $ContentType
    }
    return Invoke-WebRequest @parameters
}

function ConvertTo-JsonBytes {
    param([Parameter(Mandatory)] [object]$Value)
    return $utf8.GetBytes(($Value | ConvertTo-Json -Depth 12 -Compress))
}

function Assert-Success {
    param(
        [Parameter(Mandatory)] $Response,
        [Parameter(Mandatory)] [string]$Context,
        [int[]]$Allowed = @(200, 201, 202)
    )
    if ($Response.StatusCode -notin $Allowed) {
        $body = $Response.Content
        if ($body -is [byte[]]) { $body = $utf8.GetString($body) }
        throw "$Context failed (HTTP $($Response.StatusCode)): $body"
    }
}

function Ensure-Store {
    param(
        [Parameter(Mandatory)] [object]$Item,
        [Parameter(Mandatory)] [string]$DestinationDirectory
    )
    if ($Item.Kind -eq 'raster') {
        $fileName = Split-Path $Item.SourcePath -Leaf
        $storeBody = @{
            coverageStore = @{
                name = $Item.Layer
                type = 'GeoTIFF'
                enabled = $true
                workspace = @{ name = $Workspace }
                url = "file:data/$Workspace/$($Item.Layer)/$fileName"
            }
        }
        $existing = Invoke-GeoServerRest -Method Get -Path "/rest/workspaces/$Workspace/coveragestores/$($Item.Layer).json"
        if ($existing.StatusCode -eq 200) {
            $response = Invoke-GeoServerRest -Method Put -Path "/rest/workspaces/$Workspace/coveragestores/$($Item.Layer)" -Body (ConvertTo-JsonBytes $storeBody)
            Assert-Success $response "Update coverage store $($Item.Layer)"
        } else {
            $response = Invoke-GeoServerRest -Method Post -Path "/rest/workspaces/$Workspace/coveragestores" -Body (ConvertTo-JsonBytes $storeBody)
            Assert-Success $response "Create coverage store $($Item.Layer)"
        }

        $coverageBody = @{
            coverage = @{
                name = $Item.Layer
                nativeName = $Item.Layer
                title = $Item.Title
                enabled = $true
                srs = 'EPSG:4326'
                projectionPolicy = 'FORCE_DECLARED'
            }
        }
        $coveragePath = "/rest/workspaces/$Workspace/coveragestores/$($Item.Layer)/coverages/$($Item.Layer).json"
        $existingCoverage = Invoke-GeoServerRest -Method Get -Path $coveragePath
        if ($existingCoverage.StatusCode -eq 200) {
            $response = Invoke-GeoServerRest -Method Put -Path "/rest/workspaces/$Workspace/coveragestores/$($Item.Layer)/coverages/$($Item.Layer)" -Body (ConvertTo-JsonBytes $coverageBody)
            Assert-Success $response "Update coverage $($Item.Layer)"
        } else {
            $response = Invoke-GeoServerRest -Method Post -Path "/rest/workspaces/$Workspace/coveragestores/$($Item.Layer)/coverages?recalculate=nativebbox,latlonbbox" -Body (ConvertTo-JsonBytes $coverageBody)
            Assert-Success $response "Create coverage $($Item.Layer)"
        }
        return
    }

    $connectionUrl = 'file:/' + $DestinationDirectory.Replace('\', '/') + '/'
    $storeBody = @{
        dataStore = @{
            name = $Item.Layer
            type = 'Shapefile'
            enabled = $true
            workspace = @{ name = $Workspace }
            connectionParameters = @{
                entry = @(
                    @{ '@key' = 'namespace'; '$' = "http://$Workspace" },
                    @{ '@key' = 'url'; '$' = $connectionUrl }
                )
            }
        }
    }
    $existing = Invoke-GeoServerRest -Method Get -Path "/rest/workspaces/$Workspace/datastores/$($Item.Layer).json"
    if ($existing.StatusCode -eq 200) {
        $response = Invoke-GeoServerRest -Method Put -Path "/rest/workspaces/$Workspace/datastores/$($Item.Layer)" -Body (ConvertTo-JsonBytes $storeBody)
        Assert-Success $response "Update shapefile datastore $($Item.Layer)"
    } else {
        $response = Invoke-GeoServerRest -Method Post -Path "/rest/workspaces/$Workspace/datastores" -Body (ConvertTo-JsonBytes $storeBody)
        Assert-Success $response "Create shapefile datastore $($Item.Layer)"
    }

    $featureTypeBody = @{
        featureType = @{
            name = $Item.Layer
            nativeName = $Item.Layer
            title = $Item.Title
            enabled = $true
            srs = 'EPSG:4326'
            projectionPolicy = 'FORCE_DECLARED'
        }
    }
    $existingFeatureType = Invoke-GeoServerRest -Method Get -Path "/rest/workspaces/$Workspace/datastores/$($Item.Layer)/featuretypes/$($Item.Layer).json"
    if ($existingFeatureType.StatusCode -eq 200) {
        $response = Invoke-GeoServerRest -Method Put -Path "/rest/workspaces/$Workspace/datastores/$($Item.Layer)/featuretypes/$($Item.Layer)?recalculate=nativebbox,latlonbbox" -Body (ConvertTo-JsonBytes $featureTypeBody)
        Assert-Success $response "Update feature type $($Item.Layer)"
    } else {
        $response = Invoke-GeoServerRest -Method Post -Path "/rest/workspaces/$Workspace/datastores/$($Item.Layer)/featuretypes?recalculate=nativebbox,latlonbbox" -Body (ConvertTo-JsonBytes $featureTypeBody)
        Assert-Success $response "Create feature type $($Item.Layer)"
    }
}

function Ensure-Style {
    param([Parameter(Mandatory)] [object]$StyleItem)
    $name = $StyleItem.Style
    $sldPath = Join-Path $styleDir "$name.sld"
    if (-not (Test-Path -LiteralPath $sldPath)) { throw "SLD not found: $sldPath" }

    $existingStyle = Invoke-GeoServerRest -Method Get -Path "/rest/styles/$name.json"
    if ($existingStyle.StatusCode -ne 200) {
        $metadata = "<style><name>$name</name><filename>$name.sld</filename></style>"
        $created = Invoke-GeoServerRest -Method Post -Path '/rest/styles' -Body $utf8.GetBytes($metadata) -ContentType 'application/xml'
        Assert-Success $created "Create style $name"
    }
    $sldBytes = [IO.File]::ReadAllBytes($sldPath)
    $uploaded = Invoke-GeoServerRest -Method Put -Path "/rest/styles/$name" -Body $sldBytes -ContentType 'application/vnd.ogc.sld+xml'
    Assert-Success $uploaded "Upload SLD $name"

    $layerBody = "<layer><defaultStyle><name>$name</name></defaultStyle></layer>"
    $assigned = Invoke-GeoServerRest -Method Put -Path "/rest/layers/${Workspace}:$($StyleItem.Layer)" -Body $utf8.GetBytes($layerBody) -ContentType 'application/xml'
    Assert-Success $assigned "Assign style $name to $($StyleItem.Layer)"
}

Write-Host "Preflight: $($layers.Count) layers, workspace data dir = $workspaceDataDir"
$workspaceResponse = Invoke-GeoServerRest -Method Get -Path "/rest/workspaces/$Workspace.json"
Assert-Success $workspaceResponse "Read workspace $Workspace"

foreach ($item in $layers) {
    $sourcePath = Join-Path $SourceRoot $item.SourcePath
    if (-not (Test-Path -LiteralPath $sourcePath)) { throw "Source data not found: $sourcePath" }
    $destinationDirectory = [IO.Path]::GetFullPath((Join-Path $workspaceDataDir $item.Layer))
    if (-not $destinationDirectory.StartsWith($workspaceDataDir + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Destination escaped workspace data directory: $destinationDirectory"
    }
    New-Item -ItemType Directory -Path $destinationDirectory -Force | Out-Null

    if ($item.Kind -eq 'raster') {
        $fileName = Split-Path $sourcePath -Leaf
        Copy-Item -LiteralPath $sourcePath -Destination (Join-Path $destinationDirectory $fileName) -Force
        foreach ($suffix in @('.ovr', '.aux.xml')) {
            $auxSource = "$sourcePath$suffix"
            if (Test-Path -LiteralPath $auxSource) {
                Copy-Item -LiteralPath $auxSource -Destination (Join-Path $destinationDirectory "$fileName$suffix") -Force
            }
        }
    } else {
        $sourceDir = Split-Path $sourcePath -Parent
        $baseName = [IO.Path]::GetFileNameWithoutExtension($sourcePath)
        foreach ($extension in @('.shp', '.shx', '.dbf', '.prj', '.cpg', '.qix')) {
            $part = Join-Path $sourceDir "$baseName$extension"
            if (Test-Path -LiteralPath $part) {
                Copy-Item -LiteralPath $part -Destination (Join-Path $destinationDirectory "$baseName$extension") -Force
            } elseif ($extension -ne '.cpg' -and $extension -ne '.qix') {
                throw "Required shapefile component missing: $part"
            }
        }
    }

    Ensure-Store -Item $item -DestinationDirectory $destinationDirectory
    Write-Host "[OK] $($item.Kind) ${Workspace}:$($item.Layer)"
}

$styles = Import-Csv -LiteralPath $styleManifest
foreach ($styleItem in $styles) {
    Ensure-Style -StyleItem $styleItem
    Write-Host "[OK] style $($styleItem.Style) -> $($styleItem.Layer)"
}

Write-Host "Published $($layers.Count) ice-rock risk layers and $($styles.Count) styles to $Workspace."