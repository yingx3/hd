$ErrorActionPreference = 'Stop'
$outDir = Join-Path $PSScriptRoot '..\deploy\geoserver\ice_rock_risk_styles'
New-Item -ItemType Directory -Path $outDir -Force | Out-Null
$manifest = [System.Collections.Generic.List[object]]::new()
$utf8 = [Text.UTF8Encoding]::new($false)

function Save-Style([string]$Style, [string]$Layer, [string]$Sld) {
    [IO.File]::WriteAllText((Join-Path $outDir "$Style.sld"), $Sld, $utf8)
    $manifest.Add([pscustomobject]@{ Style = $Style; Layer = $Layer })
}

function New-RasterRampStyle([string]$Style, [string]$Layer, [string]$Title, [array]$Entries) {
    $xmlEntries = foreach ($entry in $Entries) {
        $opacity = if ($null -ne $entry.Opacity) { " opacity=`"$($entry.Opacity)`"" } else { '' }
        $label = if ($entry.Label) { " label=`"$($entry.Label)`"" } else { '' }
        "<ColorMapEntry color=`"$($entry.Color)`" quantity=`"$($entry.Quantity)`"$label$opacity/>"
    }
    $sld = @"
<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">
  <NamedLayer><Name>$Layer</Name><UserStyle><Name>$Style</Name><Title>$Title</Title><FeatureTypeStyle><Rule>
    <RasterSymbolizer><Opacity>0.82</Opacity><ColorMap type="ramp">$($xmlEntries -join '')</ColorMap></RasterSymbolizer>
  </Rule></FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-Style $Style $Layer $sld
}

function New-RasterValuesStyle([string]$Style, [string]$Layer, [string]$Title, [array]$Entries) {
    $xmlEntries = foreach ($entry in $Entries) {
        $opacity = if ($null -ne $entry.Opacity) { " opacity=`"$($entry.Opacity)`"" } else { '' }
        $label = if ($entry.Label) { " label=`"$($entry.Label)`"" } else { '' }
        "<ColorMapEntry color=`"$($entry.Color)`" quantity=`"$($entry.Quantity)`"$label$opacity/>"
    }
    $sld = @"
<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">
  <NamedLayer><Name>$Layer</Name><UserStyle><Name>$Style</Name><Title>$Title</Title><FeatureTypeStyle><Rule>
    <RasterSymbolizer><Opacity>0.82</Opacity><ColorMap type="values">$($xmlEntries -join '')</ColorMap></RasterSymbolizer>
  </Rule></FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-Style $Style $Layer $sld
}

function New-CategoryPolygonStyle([string]$Style, [string]$Layer, [string]$Title, [string]$Field, [array]$Cases, [string]$OtherColor, [double]$OtherOpacity) {
    $rules = foreach ($case in $Cases) {
        "<Rule><Name>$($case.Value)</Name><ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>$Field</ogc:PropertyName><ogc:Literal>$($case.Value)</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter><PolygonSymbolizer><Fill><CssParameter name=`"fill`">$($case.Color)</CssParameter><CssParameter name=`"fill-opacity`">$($case.Opacity)</CssParameter></Fill><Stroke><CssParameter name=`"stroke`">$($case.Stroke)</CssParameter><CssParameter name=`"stroke-width`">$($case.Width)</CssParameter></Stroke></PolygonSymbolizer></Rule>"
    }
    $other = if ($OtherColor) {
        "<Rule><Name>其他</Name><ElseFilter/><PolygonSymbolizer><Fill><CssParameter name=`"fill`">$OtherColor</CssParameter><CssParameter name=`"fill-opacity`">$OtherOpacity</CssParameter></Fill><Stroke><CssParameter name=`"stroke`">#9bdff2</CssParameter><CssParameter name=`"stroke-width`">0.4</CssParameter></Stroke></PolygonSymbolizer></Rule>"
    } else { '' }
    $sld = @"
<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld" xmlns:ogc="http://www.opengis.net/ogc">
  <NamedLayer><Name>$Layer</Name><UserStyle><Name>$Style</Name><Title>$Title</Title><FeatureTypeStyle>$($rules -join '')$other</FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-Style $Style $Layer $sld
}

function New-PolygonStyle([string]$Style, [string]$Layer, [string]$Title, [string]$Fill, [string]$Stroke, [double]$Opacity) {
    $sld = @"
<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">
  <NamedLayer><Name>$Layer</Name><UserStyle><Name>$Style</Name><Title>$Title</Title><FeatureTypeStyle><Rule>
    <PolygonSymbolizer><Fill><CssParameter name="fill">$Fill</CssParameter><CssParameter name="fill-opacity">$Opacity</CssParameter></Fill><Stroke><CssParameter name="stroke">$Stroke</CssParameter><CssParameter name="stroke-width">0.6</CssParameter></Stroke></PolygonSymbolizer>
  </Rule></FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-Style $Style $Layer $sld
}

function New-PointStyle([string]$Style, [string]$Layer, [string]$Title, [string]$Color, [string]$Stroke, [int]$Size) {
    $sld = @"
<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">
  <NamedLayer><Name>$Layer</Name><UserStyle><Name>$Style</Name><Title>$Title</Title><FeatureTypeStyle><Rule>
    <PointSymbolizer><Graphic><Mark><WellKnownName>circle</WellKnownName><Fill><CssParameter name="fill">$Color</CssParameter></Fill><Stroke><CssParameter name="stroke">$Stroke</CssParameter><CssParameter name="stroke-width">1.4</CssParameter></Stroke></Mark><Size>$Size</Size></Graphic></PointSymbolizer>
  </Rule></FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-Style $Style $Layer $sld
}

function New-CategoryPointStyle([string]$Style, [string]$Layer, [string]$Title, [string]$Field, [array]$Cases) {
    $rules = foreach ($case in $Cases) {
        "<Rule><Name>$($case.Value)</Name><ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>$Field</ogc:PropertyName><ogc:Literal>$($case.Value)</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter><PointSymbolizer><Graphic><Mark><WellKnownName>circle</WellKnownName><Fill><CssParameter name=`"fill`">$($case.Color)</CssParameter></Fill><Stroke><CssParameter name=`"stroke`">#f4fbff</CssParameter><CssParameter name=`"stroke-width`">1.4</CssParameter></Stroke></Mark><Size>$($case.Size)</Size></Graphic></PointSymbolizer></Rule>"
    }
    $sld = @"
<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld" xmlns:ogc="http://www.opengis.net/ogc">
  <NamedLayer><Name>$Layer</Name><UserStyle><Name>$Style</Name><Title>$Title</Title><FeatureTypeStyle>$($rules -join '')</FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-Style $Style $Layer $sld
}

function E([double]$Quantity, [string]$Color, [string]$Label = '', $Opacity = $null) {
    [pscustomobject]@{ Quantity = $Quantity; Color = $Color; Label = $Label; Opacity = $Opacity }
}

New-RasterRampStyle 'ice_rock_risk_spi' 'spi' '河流功率指数 SPI' @(
    (E -3.8531 '#54278f'), (E -1 '#4361ee'), (E 3 '#4cc9f0'), (E 8 '#2ec4b6'), (E 14 '#f9c74f'), (E 19.7742 '#ef476f')
)
New-RasterRampStyle 'ice_rock_risk_terrain_roughness' 'terrain_roughness' '地形粗糙度' @(
    (E 1 '#243b53'), (E 5 '#2a9d8f'), (E 10 '#8bd3dd'), (E 18 '#f9c74f'), (E 25 '#f9844a'), (E 34.1245 '#ef476f')
)
New-RasterRampStyle 'ice_rock_risk_relief_amplitude' 'relief_amplitude' '地形起伏度' @(
    (E 0 '#f7fbff'), (E 300 '#c6dbef'), (E 800 '#6baed6'), (E 1500 '#fb6a4a'), (E 2200 '#d94801'), (E 2937.9417 '#7f0000')
)
New-RasterRampStyle 'ice_rock_risk_dissection_depth' 'dissection_depth' '地表切割深度' @(
    (E 0 '#f7fbff'), (E 300 '#bdd7e7'), (E 800 '#6baed6'), (E 1500 '#fb6a4a'), (E 2200 '#d94801'), (E 3023.7937 '#7f0000')
)
New-RasterRampStyle 'ice_rock_risk_elev_cv' 'elev_cv' '高程变异系数' @(
    (E 0 '#f7fbff'), (E 0.03 '#9ecae1'), (E 0.08 '#fdae6b'), (E 0.14 '#e6550d'), (E 0.2133 '#a63603')
)
New-RasterRampStyle 'ice_rock_risk_local_relief' 'local_relief' '相对高差' @(
    (E 0 '#ffffe5'), (E 300 '#fee391'), (E 800 '#fec44f'), (E 1500 '#fe9929'), (E 2500 '#d95f0e'), (E 3750 '#662506')
)
New-RasterValuesStyle 'ice_rock_risk_uplift_zone_code' 'uplift_zone_code' '构造隆升分区' @(
    (E 0 '#000000' 'NoData' 0), (E 1 '#4cc9f0' '弱/非隆升区'), (E 2 '#ef476f' '强隆升区')
)
New-RasterRampStyle 'ice_rock_risk_human_influence_hii' 'human_influence_hii' '人类影响指数 HII' @(
    (E 0 '#2d6a4f'), (E 2 '#74c69d'), (E 5 '#f9c74f'), (E 10 '#f9844a'), (E 15 '#d62828'), (E 20 '#7f0000')
)
New-RasterValuesStyle 'ice_rock_risk_slope_susc_3lvl' 'slope_landslide_susc_3lvl' '斜坡单元滑坡易发性三级栅格' @(
    (E 0 '#000000' 'NoData' 0), (E 1 '#2c7bb6' '低易发'), (E 2 '#f3d34a' '中易发'), (E 3 '#ff4d4f' '高易发')
)
New-RasterRampStyle 'ice_rock_risk_glacier_velocity' 'glacier_velocity_2017_2018_ma' '冰川表面流速（2017–2018）' @(
    (E 0.017 '#0b3d91'), (E 0.6006 '#2b8cbe'), (E 10 '#7bccc4'), (E 50 '#feb24c'), (E 200 '#f03b20'), (E 800 '#bd0026'), (E 1878.08 '#67000d')
)
New-RasterValuesStyle 'ice_rock_risk_ice_rock_code' 'ice_rock_avalanche_zones_code' '冰岩崩风险区编码栅格' @(
    (E 0 '#000000' '未入选' 0), (E 1 '#ff4d4f' '自动筛选'), (E 2 '#9b5de5' '历史补入'), (E 3 '#f15bb5' '自动且历史重合'), (E 4 '#4cc9f0' '高易发有冰缺流速'), (E 255 '#000000' 'NoData' 0)
)

$slopeCases = @(
    [pscustomobject]@{ Value='1'; Color='#2c7bb6'; Stroke='#8bc9ec'; Opacity='0.18'; Width='0.25' },
    [pscustomobject]@{ Value='2'; Color='#f3d34a'; Stroke='#fff1a0'; Opacity='0.18'; Width='0.25' },
    [pscustomobject]@{ Value='3'; Color='#ff4d4f'; Stroke='#ffd4d4'; Opacity='0.22'; Width='0.3' }
)
New-CategoryPolygonStyle 'ice_rock_risk_slope_units' 'slope_units_10604' '斜坡单元（10,604个）' 'susc_lvl' $slopeCases '#4cc9f0' 0.05

$zoneCases = @(
    [pscustomobject]@{ Value='1'; Color='#ff4d4f'; Stroke='#ffd4d4'; Opacity='0.52'; Width='0.8' },
    [pscustomobject]@{ Value='2'; Color='#9b5de5'; Stroke='#eadcff'; Opacity='0.58'; Width='0.9' },
    [pscustomobject]@{ Value='3'; Color='#f15bb5'; Stroke='#ffd9f0'; Opacity='0.62'; Width='1' }
)
New-CategoryPolygonStyle 'ice_rock_risk_ice_rock_zones' 'ice_rock_avalanche_zones_101' '冰岩崩风险区（101个单元）' 'ice_code' $zoneCases '#4cc9f0' 0.08

$reviewCases = @(
    [pscustomobject]@{ Value='source_patch'; Color='#ff4d4f'; Stroke='#ffd4d4'; Opacity='0.5'; Width='1' },
    [pscustomobject]@{ Value='rear_catch'; Color='#4cc9f0'; Stroke='#d6f7ff'; Opacity='0.38'; Width='1' },
    [pscustomobject]@{ Value='rear_gentle'; Color='#2ec4b6'; Stroke='#c9fff4'; Opacity='0.48'; Width='1' }
)
New-CategoryPolygonStyle 'ice_rock_risk_review_evidence' 'review_targets_evidence_2' '后端汇水核查地形证据' 'evid_type' $reviewCases '#7c93a8' 0.12

New-PolygonStyle 'ice_rock_risk_glacier_inventory' 'glacier_inventory_study_area' '研究区冰川编目（3,126条）' '#8bd3dd' '#d6fbff' 0.2
New-PointStyle 'ice_rock_risk_historical_events' 'historical_ice_rock_events_11' '历史冰岩崩事件（11处）' '#ff8a65' '#fff1eb' 11
$originCases = @(
    [pscustomobject]@{ Value='History'; Color='#ff8a65'; Size=12 },
    [pscustomobject]@{ Value='Survey'; Color='#9b5de5'; Size=11 },
    [pscustomobject]@{ Value='Review'; Color='#4cc9f0'; Size=13 }
)
New-CategoryPointStyle 'ice_rock_risk_risk_points' 'risk_sources_and_review_pts_20' '风险源与待核查点（20处）' 'origin' $originCases

$manifest | Sort-Object Layer | Export-Csv -LiteralPath (Join-Path $outDir 'manifest.csv') -NoTypeInformation -Encoding utf8
Write-Host "Generated $($manifest.Count) styles in $outDir"