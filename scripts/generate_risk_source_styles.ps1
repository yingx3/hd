$ErrorActionPreference = 'Stop'
$outDir = Join-Path $PSScriptRoot '..\deploy\geoserver\risk_source_styles'
New-Item -ItemType Directory -Path $outDir -Force | Out-Null
$manifest = [System.Collections.Generic.List[object]]::new()
$utf8 = [Text.UTF8Encoding]::new($false)

function Save-RiskStyle([string]$Style, [string]$Layer, [string]$Sld) {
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
    <RasterSymbolizer><Opacity>0.78</Opacity><ColorMap type="ramp">$($xmlEntries -join '')</ColorMap></RasterSymbolizer>
  </Rule></FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-RiskStyle $Style $Layer $sld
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
    <RasterSymbolizer><Opacity>0.78</Opacity><ColorMap type="values">$($xmlEntries -join '')</ColorMap></RasterSymbolizer>
  </Rule></FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-RiskStyle $Style $Layer $sld
}

function New-RasterIntervalsStyle([string]$Style, [string]$Layer, [string]$Title, [array]$Entries) {
    $xmlEntries = foreach ($entry in $Entries) {
        $opacity = if ($null -ne $entry.Opacity) { " opacity=`"$($entry.Opacity)`"" } else { '' }
        $label = if ($entry.Label) { " label=`"$($entry.Label)`"" } else { '' }
        "<ColorMapEntry color=`"$($entry.Color)`" quantity=`"$($entry.Quantity)`"$label$opacity/>"
    }
    $sld = @"
<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">
  <NamedLayer><Name>$Layer</Name><UserStyle><Name>$Style</Name><Title>$Title</Title><FeatureTypeStyle><Rule>
    <RasterSymbolizer><Opacity>0.76</Opacity><ColorMap type="intervals" extended="false">$($xmlEntries -join '')</ColorMap></RasterSymbolizer>
  </Rule></FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-RiskStyle $Style $Layer $sld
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
    Save-RiskStyle $Style $Layer $sld
}

function New-LineStyle([string]$Style, [string]$Layer, [string]$Title, [string]$Color, [double]$Width, [string]$Dash) {
    $dashXml = if ($Dash) { "<CssParameter name=`"stroke-dasharray`">$Dash</CssParameter>" } else { '' }
    $sld = @"
<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">
  <NamedLayer><Name>$Layer</Name><UserStyle><Name>$Style</Name><Title>$Title</Title><FeatureTypeStyle><Rule>
    <LineSymbolizer><Stroke><CssParameter name="stroke">$Color</CssParameter><CssParameter name="stroke-width">$Width</CssParameter><CssParameter name="stroke-linecap">round</CssParameter>$dashXml</Stroke></LineSymbolizer>
  </Rule></FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-RiskStyle $Style $Layer $sld
}

function New-PolygonStyle([string]$Style, [string]$Layer, [string]$Title, [string]$Fill, [string]$Stroke, [double]$Opacity) {
    $sld = @"
<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">
  <NamedLayer><Name>$Layer</Name><UserStyle><Name>$Style</Name><Title>$Title</Title><FeatureTypeStyle><Rule>
    <PolygonSymbolizer><Fill><CssParameter name="fill">$Fill</CssParameter><CssParameter name="fill-opacity">$Opacity</CssParameter></Fill><Stroke><CssParameter name="stroke">$Stroke</CssParameter><CssParameter name="stroke-width">0.7</CssParameter></Stroke></PolygonSymbolizer>
  </Rule></FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-RiskStyle $Style $Layer $sld
}

function New-CategoryPolygonStyle([string]$Style, [string]$Layer, [string]$Title, [string]$Field, [array]$Cases, [string]$ElseFill = '#4cc9f0', [double]$ElseOpacity = 0.2) {
    $rules = foreach ($case in $Cases) {
        "<Rule><Name>$($case.Value)</Name><ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>$Field</ogc:PropertyName><ogc:Literal>$($case.Value)</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter><PolygonSymbolizer><Fill><CssParameter name=`"fill`">$($case.Color)</CssParameter><CssParameter name=`"fill-opacity`">$($case.Opacity)</CssParameter></Fill><Stroke><CssParameter name=`"stroke`">$($case.Stroke)</CssParameter><CssParameter name=`"stroke-width`">0.8</CssParameter></Stroke></PolygonSymbolizer></Rule>"
    }
    $sld = @"
<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld" xmlns:ogc="http://www.opengis.net/ogc">
  <NamedLayer><Name>$Layer</Name><UserStyle><Name>$Style</Name><Title>$Title</Title><FeatureTypeStyle>$($rules -join '')<Rule><Name>其他</Name><ElseFilter/><PolygonSymbolizer><Fill><CssParameter name="fill">$ElseFill</CssParameter><CssParameter name="fill-opacity">$ElseOpacity</CssParameter></Fill><Stroke><CssParameter name="stroke">#9bdff2</CssParameter><CssParameter name="stroke-width">0.45</CssParameter></Stroke></PolygonSymbolizer></Rule></FeatureTypeStyle></UserStyle></NamedLayer>
</StyledLayerDescriptor>
"@
    Save-RiskStyle $Style $Layer $sld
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
    Save-RiskStyle $Style $Layer $sld
}

function E($Quantity, $Color, $Label = '', $Opacity = $null) {
    [pscustomobject]@{ Quantity = $Quantity; Color = $Color; Label = $Label; Opacity = $Opacity }
}

New-RasterRampStyle 'risk_source_elevation_dem' 'elevation_dem' '高程 DEM' @(
    (E 546 '#173b63'), (E 1200 '#1f6f8b'), (E 2200 '#2ec4b6'), (E 3600 '#8bd3dd'), (E 5200 '#d9ed92'), (E 7337 '#f9c74f')
)
New-RasterRampStyle 'risk_source_slope_deg' 'slope_deg' '坡度' @(
    (E 0 '#213b63'), (E 8 '#2a6f97'), (E 18 '#4cc9f0'), (E 30 '#f9c74f'), (E 45 '#f9844a'), (E 60 '#ef476f'), (E 89 '#9b5de5')
)
New-RasterIntervalsStyle 'risk_source_aspect_deg' 'aspect_deg' '坡向' @(
    (E 0 '#ff6b6b' '北'), (E 45 '#ff9f43' '东北'), (E 90 '#ffd166' '东'), (E 135 '#8ac926' '东南'), (E 180 '#2ec4b6' '南'), (E 225 '#4cc9f0' '西南'), (E 270 '#4361ee' '西'), (E 315 '#9b5de5' '西北'), (E 360 '#ff6b6b' '北')
)
New-RasterRampStyle 'risk_source_twi' 'twi' '地形湿度指数 TWI' @(
    (E -0.2 '#4c1d95'), (E 3 '#4361ee'), (E 8 '#4cc9f0'), (E 15 '#2ec4b6'), (E 22 '#b8f2e6'), (E 27.5 '#f9c74f')
)
New-RasterRampStyle 'risk_source_fault_density' 'fault_density' '断层密度' @(
    (E 0 '#14213d'), (E 10 '#3a0ca3'), (E 30 '#4361ee'), (E 50 '#4cc9f0'), (E 70 '#f9c74f'), (E 97 '#ef476f')
)
New-RasterRampStyle 'risk_source_pga_g' 'pga_g' '地震动峰值加速度 PGA' @(
    (E 0.15 '#1d3557'), (E 0.2 '#2a9d8f'), (E 0.27 '#4cc9f0'), (E 0.34 '#ffd166'), (E 0.4 '#ef476f')
)
New-RasterRampStyle 'risk_source_fvc' 'fvc' '植被覆盖度 FVC' @(
    (E 0.01 '#6a4c93'), (E 0.2 '#4361ee'), (E 0.4 '#4cc9f0'), (E 0.7 '#2ec4b6'), (E 1 '#b8f2e6')
)
New-RasterValuesStyle 'risk_source_rock_type_code' 'rock_type_code' '岩体类型编码' @(
    (E 1 '#4cc9f0' '类型1'), (E 2 '#4361ee' '类型2'), (E 3 '#9b5de5' '类型3'), (E 4 '#f15bb5' '类型4'), (E 5 '#f9c74f' '类型5'), (E 15 '#000000' 'NoData' 0)
)
New-RasterRampStyle 'risk_source_annual_precip_mm' 'annual_precip_mm' '年降水量' @(
    (E 300 '#5e548e'), (E 500 '#4361ee'), (E 800 '#4cc9f0'), (E 1200 '#2ec4b6'), (E 1800 '#b8f2e6'), (E 2500 '#f9c74f')
)
New-RasterValuesStyle 'risk_source_landslide_susceptibility_5class' 'landslide_susceptibility_5class' '区域滑坡易发性 5 级' @(
    (E 0 '#000000' 'NoData' 0), (E 1 '#2c7bb6' '低'), (E 2 '#77bfd8' '较低'), (E 3 '#f3d34a' '中'), (E 4 '#ff9f43' '较高'), (E 5 '#ff4d4f' '高')
)
New-RasterRampStyle 'risk_source_landslide_susceptibility_score' 'landslide_susceptibility_score' '区域滑坡易发性连续评分' @(
    (E 0 '#2c7bb6'), (E 670 '#77bfd8'), (E 890 '#4cc9f0'), (E 1165 '#f3d34a'), (E 1557 '#ff9f43'), (E 2100 '#ff4d4f'), (E 2903 '#9b5de5')
)
New-PolygonStyle 'risk_source_glacial_lakes' 'SETP_Glacial_Lake_Inventory_2023_v1' '2023年冰湖编目' '#36d6e7' '#d6fbff' 0.48
New-PointStyle 'risk_source_landslides_116' 'landslides_116' '历史滑坡 116 点' '#f15bb5' '#ffe3f7' 9
New-PointStyle 'risk_source_rockfalls_149' 'rockfalls_149' '历史崩塌 149 点' '#ff9f1c' '#fff0d1' 8
New-PointStyle 'risk_source_debris_flows_170' 'debris_flows_170_ref' '历史泥石流 170 点' '#9b5de5' '#f2e7ff' 8
New-LineStyle 'risk_source_major_rivers' 'major_rivers' '三大受纳干流' '#25c9d0' 2.4 ''
New-LineStyle 'risk_source_river_network' 'river_network_68' '区域水系' '#4cc9f0' 1.2 '5 3'
New-LineStyle 'risk_source_study_boundary' 'study_area_boundary' '研究区边界' '#f9c74f' 2.2 '8 4'
$catchmentCases = @(
    [pscustomobject]@{ Value='极高'; Color='#ef476f'; Stroke='#ffd7e1'; Opacity='0.58' },
    [pscustomobject]@{ Value='高'; Color='#f9844a'; Stroke='#ffe3cd'; Opacity='0.54' },
    [pscustomobject]@{ Value='中'; Color='#f9c74f'; Stroke='#fff3b8'; Opacity='0.48' },
    [pscustomobject]@{ Value='较低'; Color='#4cc9f0'; Stroke='#d6f7ff'; Opacity='0.42' },
    [pscustomobject]@{ Value='低'; Color='#2ec4b6'; Stroke='#c9fff4'; Opacity='0.38' }
)
New-CategoryPolygonStyle 'risk_source_gully_catchments' 'gully_catchments_601' '601条沟谷细化流域' 'src_level' $catchmentCases '#4cc9f0' 0.12
New-LineStyle 'risk_source_gully_main_channels' 'gully_main_channels_601' '601条主沟道' '#2ec4b6' 1.6 ''
New-PointStyle 'risk_source_gully_outlets' 'gully_outlets_601' '601个沟口点' '#f9c74f' '#fff8d6' 6
New-PointStyle 'risk_source_river_confluences' 'river_confluences_515' '515个正式汇入口' '#7bdff2' '#e5fcff' 6
$hazCases = @(
    [pscustomobject]@{ Value='I'; Color='#ff4d4f'; Stroke='#ffd4d4'; Opacity='0.72' },
    [pscustomobject]@{ Value='II'; Color='#ff9f43'; Stroke='#ffe0b8'; Opacity='0.68' },
    [pscustomobject]@{ Value='III'; Color='#f3d34a'; Stroke='#fff3ad'; Opacity='0.58' },
    [pscustomobject]@{ Value='IV'; Color='#27c9a5'; Stroke='#9cf1dd'; Opacity='0.46' }
)
New-CategoryPolygonStyle 'risk_source_damming_assessment' 'damming_assessment_601' '601条沟谷堵江评价与分级' 'haz_lvl' $hazCases '#7c93a8' 0.12
$hazPointCases = @(
    [pscustomobject]@{ Value='I'; Color='#ff4d4f'; Size=14 },
    [pscustomobject]@{ Value='II'; Color='#ff9f43'; Size=12 },
    [pscustomobject]@{ Value='III'; Color='#f3d34a'; Size=11 },
    [pscustomobject]@{ Value='IV'; Color='#27c9a5'; Size=10 }
)
New-CategoryPointStyle 'risk_source_predicted_damming_points' 'predicted_damming_points_44' '44处预测堵江点' 'haz_lvl' $hazPointCases
$zoneCases = @(
    [pscustomobject]@{ Value='1'; Color='#2c7bb6'; Stroke='#8bc9ec'; Opacity='0.36' },
    [pscustomobject]@{ Value='2'; Color='#f3d34a'; Stroke='#fff1a0'; Opacity='0.36' },
    [pscustomobject]@{ Value='3'; Color='#ff9f43'; Stroke='#ffe0b8'; Opacity='0.44' },
    [pscustomobject]@{ Value='4'; Color='#ff4d4f'; Stroke='#ffd4d4'; Opacity='0.5' }
)
New-CategoryPolygonStyle 'risk_source_tectonic_fault_zoning' 'tectonic_fault_zoning_4lvl' '构造—断裂 4 级靶区' 'level_cd' $zoneCases '#4cc9f0' 0.16
New-PointStyle 'risk_source_hidden_landslide_points' 'hidden_damming_landslides_pts_7' '7处隐伏型堵江滑坡/崩塌点' '#f15bb5' '#ffe3f7' 11
New-LineStyle 'risk_source_hidden_landslide_outline' 'hidden_damming_landslides_lines_7' '7处隐伏型滑坡轮廓线' '#ff8a65' 3 '8 5'
New-LineStyle 'risk_source_hidden_debris_flow_outline' 'hidden_damming_debris_flows_lines_2' '2处隐伏型冰川泥石流轮廓线' '#36d6e7' 3 '9 5'

$manifest | Sort-Object Layer | Export-Csv -LiteralPath (Join-Path $outDir 'manifest.csv') -NoTypeInformation -Encoding utf8
Write-Host "Generated $($manifest.Count) styles in $outDir"