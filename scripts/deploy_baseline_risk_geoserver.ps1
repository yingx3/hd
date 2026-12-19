param(
    [string]$SourceRoot = 'D:\application\xwechat_files\wxid_ximm1ef7khm222_8820\msg\file\2026-12\人口风险数据_wy261219\人口风险数据_wy261219',
    [string]$SpatialDataRoot = 'E:\softwares\GeoServer\data',
    [string]$GeoServerUrl = 'http://127.0.0.1:8090/geoserver',
    [string]$Workspace = 'ZHLXT',
    [string]$User = 'admin',
    [string]$Password = 'geoserver',
    [string]$OgrInfo = 'E:\softwares\PgSQL\bin\ogrinfo.exe'
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$styleDir = Join-Path $repoRoot 'deploy\geoserver\baseline_risk_styles'

$rasterLayer = 'linzhi_population_risk_result'
$rasterTitle = '人口风险评估结果'
$rasterStyle = 'pop_risk_result_5class'
$rasterFileName = "$rasterLayer.tif"
$rasterSource = Join-Path $SourceRoot '林芝人口风险.tif'

$vectorLayer = 'linzhi_hazard_assessment_result'
$vectorTitle = '危险性评估结果'
$vectorStyle = 'hazard_assessment_5class'
$vectorFileName = "$vectorLayer.shp"
$vectorSource = Join-Path $SourceRoot '危险性.shp'

$relativeRoot = "Evaluation\BackgroundAnalysis"
$rasterRelativeDir = Join-Path $relativeRoot $rasterLayer
$vectorRelativeDir = Join-Path $relativeRoot $vectorLayer

foreach ($required in @(
    $rasterSource,
    $vectorSource,
    [IO.Path]::ChangeExtension($vectorSource, '.shx'),
    [IO.Path]::ChangeExtension($vectorSource, '.dbf'),
    [IO.Path]::ChangeExtension($vectorSource, '.prj'),
    (Join-Path $styleDir "$rasterStyle.sld"),
    (Join-Path $styleDir "$vectorStyle.sld")
)) {
    if (-not (Test-Path -LiteralPath $required)) {
        throw "Required file not found: $required"
    }
}

$spatialRoot = [IO.Path]::GetFullPath($SpatialDataRoot).TrimEnd('\')
$workspaceFileRoot = [IO.Path]::GetFullPath((Join-Path $spatialRoot $Workspace))
if (-not $workspaceFileRoot.StartsWith($spatialRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw "Workspace data directory escaped GeoServer spatial root: $workspaceFileRoot"
}
if (-not (Test-Path -LiteralPath $workspaceFileRoot)) {
    throw "Workspace data directory not found: $workspaceFileRoot"
}

$rasterDestDir = [IO.Path]::GetFullPath((Join-Path $workspaceFileRoot $rasterRelativeDir))
$vectorDestDir = [IO.Path]::GetFullPath((Join-Path $workspaceFileRoot $vectorRelativeDir))
foreach ($dest in @($rasterDestDir, $vectorDestDir)) {
    if (-not $dest.StartsWith($workspaceFileRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Destination escaped workspace data directory: $dest"
    }
    New-Item -ItemType Directory -Path $dest -Force | Out-Null
}

# Copy raster and its georeferencing/statistics sidecars.
$rasterDest = Join-Path $rasterDestDir $rasterFileName
Copy-Item -LiteralPath $rasterSource -Destination $rasterDest -Force
$rasterTfwSource = [IO.Path]::ChangeExtension($rasterSource, '.tfw')
$rasterAuxSource = "$rasterSource.aux.xml"
$rasterOvrSource = "$rasterSource.ovr"
if (Test-Path -LiteralPath $rasterTfwSource) {
    Copy-Item -LiteralPath $rasterTfwSource -Destination ([IO.Path]::ChangeExtension($rasterDest, '.tfw')) -Force
}
if (Test-Path -LiteralPath $rasterAuxSource) {
    Copy-Item -LiteralPath $rasterAuxSource -Destination "$rasterDest.aux.xml" -Force
}
if (Test-Path -LiteralPath $rasterOvrSource) {
    Copy-Item -LiteralPath $rasterOvrSource -Destination "$rasterDest.ovr" -Force
}

# Copy shapefile components. GeoServer uses layer.qix for the spatial index.
$vectorDest = Join-Path $vectorDestDir $vectorFileName
foreach ($ext in @('.shp', '.shx', '.dbf', '.prj')) {
    $src = [IO.Path]::ChangeExtension($vectorSource, $ext)
    $dst = [IO.Path]::ChangeExtension($vectorDest, $ext)
    if (-not (Test-Path -LiteralPath $src)) { throw "Required shapefile component missing: $src" }
    Copy-Item -LiteralPath $src -Destination $dst -Force
}
$vectorCpgSource = [IO.Path]::ChangeExtension($vectorSource, '.cpg')
if (Test-Path -LiteralPath $vectorCpgSource) {
    Copy-Item -LiteralPath $vectorCpgSource -Destination ([IO.Path]::ChangeExtension($vectorDest, '.cpg')) -Force
}

$qixPath = [IO.Path]::ChangeExtension($vectorDest, '.qix')
if (Test-Path -LiteralPath $qixPath) {
    Remove-Item -LiteralPath $qixPath -Force
}
if (Test-Path -LiteralPath $OgrInfo) {
    & $OgrInfo -q -sql "CREATE SPATIAL INDEX ON $vectorLayer" $vectorDest | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create shapefile spatial index for $vectorDest (exit $LASTEXITCODE)"
    }
    if (-not (Test-Path -LiteralPath $qixPath)) {
        throw "Spatial index was not created: $qixPath"
    }
    Write-Host "[OK] spatial index: $qixPath"
} else {
    Write-Warning "ogrinfo not found; GeoServer will create the spatial index on first load: $OgrInfo"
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
        TimeoutSec = 240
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
        throw "${Context} failed (HTTP $($Response.StatusCode)): $body"
    }
}

function Ensure-RasterLayer {
    $url = "file:data/$Workspace/Evaluation/BackgroundAnalysis/$rasterLayer/$rasterFileName"
    $storeBody = @{
        coverageStore = @{
            name = $rasterLayer
            type = 'GeoTIFF'
            enabled = $true
            workspace = @{ name = $Workspace }
            url = $url
        }
    }
    $existing = Invoke-GeoServerRest -Method Get -Path "/rest/workspaces/$Workspace/coveragestores/$rasterLayer.json"
    if ($existing.StatusCode -eq 200) {
        $response = Invoke-GeoServerRest -Method Put -Path "/rest/workspaces/$Workspace/coveragestores/$rasterLayer" -Body (ConvertTo-JsonBytes $storeBody)
        Assert-Success $response "Update coverage store $rasterLayer"
    } else {
        $response = Invoke-GeoServerRest -Method Post -Path "/rest/workspaces/$Workspace/coveragestores" -Body (ConvertTo-JsonBytes $storeBody)
        Assert-Success $response "Create coverage store $rasterLayer"
    }

    $coverageBody = @{
        coverage = @{
            name = $rasterLayer
            nativeName = $rasterLayer
            title = $rasterTitle
            enabled = $true
            srs = 'EPSG:4326'
            projectionPolicy = 'FORCE_DECLARED'
        }
    }
    $coveragePath = "/rest/workspaces/$Workspace/coveragestores/$rasterLayer/coverages/$rasterLayer.json"
    $existingCoverage = Invoke-GeoServerRest -Method Get -Path $coveragePath
    if ($existingCoverage.StatusCode -eq 200) {
        $response = Invoke-GeoServerRest -Method Put -Path $coveragePath -Body (ConvertTo-JsonBytes $coverageBody)
        Assert-Success $response "Update coverage $rasterLayer"
    } else {
        $response = Invoke-GeoServerRest -Method Post -Path "/rest/workspaces/$Workspace/coveragestores/$rasterLayer/coverages?recalculate=nativebbox,latlonbbox" -Body (ConvertTo-JsonBytes $coverageBody)
        Assert-Success $response "Create coverage $rasterLayer"
    }
}

function Ensure-VectorLayer {
    $url = "file:data/$Workspace/Evaluation/BackgroundAnalysis/$vectorLayer/$vectorFileName"
    $storeBody = @{
        dataStore = @{
            name = $vectorLayer
            type = 'Shapefile'
            enabled = $true
            workspace = @{ name = $Workspace }
            connectionParameters = @{
                entry = @(
                    @{ '@key' = 'namespace'; '$' = "http://localhost:8090/$Workspace" },
                    @{ '@key' = 'url'; '$' = $url },
                    @{ '@key' = 'charset'; '$' = 'UTF-8' },
                    @{ '@key' = 'filetype'; '$' = 'shapefile' },
                    @{ '@key' = 'fstype'; '$' = 'shape' },
                    @{ '@key' = 'create spatial index'; '$' = 'true' },
                    @{ '@key' = 'enable spatial index'; '$' = 'true' },
                    @{ '@key' = 'memory mapped buffer'; '$' = 'false' },
                    @{ '@key' = 'cache and reuse memory maps'; '$' = 'true' },
                    @{ '@key' = 'timezone'; '$' = 'Asia/Shanghai' }
                )
            }
        }
    }
    $existing = Invoke-GeoServerRest -Method Get -Path "/rest/workspaces/$Workspace/datastores/$vectorLayer.json"
    if ($existing.StatusCode -eq 200) {
        $response = Invoke-GeoServerRest -Method Put -Path "/rest/workspaces/$Workspace/datastores/$vectorLayer" -Body (ConvertTo-JsonBytes $storeBody)
        Assert-Success $response "Update shapefile datastore $vectorLayer"
    } else {
        $response = Invoke-GeoServerRest -Method Post -Path "/rest/workspaces/$Workspace/datastores" -Body (ConvertTo-JsonBytes $storeBody)
        Assert-Success $response "Create shapefile datastore $vectorLayer"
    }

    $featureTypeBody = @{
        featureType = @{
            name = $vectorLayer
            nativeName = $vectorLayer
            title = $vectorTitle
            enabled = $true
            srs = 'EPSG:32647'
            projectionPolicy = 'FORCE_DECLARED'
        }
    }
    $featureTypePath = "/rest/workspaces/$Workspace/datastores/$vectorLayer/featuretypes/$vectorLayer.json"
    $existingFeatureType = Invoke-GeoServerRest -Method Get -Path $featureTypePath
    if ($existingFeatureType.StatusCode -eq 200) {
        $response = Invoke-GeoServerRest -Method Put -Path $featureTypePath -Body (ConvertTo-JsonBytes $featureTypeBody)
        Assert-Success $response "Update feature type $vectorLayer"
    } else {
        $response = Invoke-GeoServerRest -Method Post -Path "/rest/workspaces/$Workspace/datastores/$vectorLayer/featuretypes?recalculate=nativebbox,latlonbbox" -Body (ConvertTo-JsonBytes $featureTypeBody)
        Assert-Success $response "Create feature type $vectorLayer"
    }
}

function Ensure-Style {
    param(
        [Parameter(Mandatory)] [string]$Layer,
        [Parameter(Mandatory)] [string]$StyleName
    )
    $sldPath = Join-Path $styleDir "$StyleName.sld"
    if (-not (Test-Path -LiteralPath $sldPath)) { throw "SLD not found: $sldPath" }

    $existingStyle = Invoke-GeoServerRest -Method Get -Path "/rest/styles/$StyleName.json"
    if ($existingStyle.StatusCode -ne 200) {
        $metadata = "<style><name>$StyleName</name><filename>$StyleName.sld</filename></style>"
        $created = Invoke-GeoServerRest -Method Post -Path '/rest/styles' -Body $utf8.GetBytes($metadata) -ContentType 'application/xml'
        Assert-Success $created "Create style $StyleName"
    }
    $sldBytes = [IO.File]::ReadAllBytes($sldPath)
    $uploaded = Invoke-GeoServerRest -Method Put -Path "/rest/styles/$StyleName" -Body $sldBytes -ContentType 'application/vnd.ogc.sld+xml'
    Assert-Success $uploaded "Upload SLD $StyleName"

    $layerBody = "<layer><defaultStyle><name>$StyleName</name></defaultStyle></layer>"
    $assigned = Invoke-GeoServerRest -Method Put -Path "/rest/layers/${Workspace}:$Layer" -Body $utf8.GetBytes($layerBody) -ContentType 'application/xml'
    Assert-Success $assigned "Assign style $StyleName to $Layer"
}

$workspaceResponse = Invoke-GeoServerRest -Method Get -Path "/rest/workspaces/$Workspace.json"
Assert-Success $workspaceResponse "Read workspace $Workspace"

Write-Host "Publishing raster layer $Workspace`:$rasterLayer"
Ensure-RasterLayer
Write-Host "[OK] raster layer $Workspace`:$rasterLayer"

Write-Host "Publishing vector layer $Workspace`:$vectorLayer"
Ensure-VectorLayer
Write-Host "[OK] vector layer $Workspace`:$vectorLayer"

Write-Host "Uploading and assigning SLD styles"
Ensure-Style -Layer $rasterLayer -StyleName $rasterStyle
Ensure-Style -Layer $vectorLayer -StyleName $vectorStyle
Write-Host "[OK] styles assigned"

Write-Host "Published $Workspace`:$rasterLayer and $Workspace`:$vectorLayer"
