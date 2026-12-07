<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld" xmlns:ogc="http://www.opengis.net/ogc">
  <NamedLayer>
    <Name>tectonic_fault_zoning_4lvl</Name>
    <UserStyle>
      <Name>risk_source_tectonic_fault_zoning</Name>
      <Title>构造—断裂 4 级靶区</Title>
      <FeatureTypeStyle>
        <Rule>
          <Name>level_1</Name><Title>1级 低</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>level_cd</ogc:PropertyName><ogc:Literal>1</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PolygonSymbolizer><Fill><CssParameter name="fill">#2c7bb6</CssParameter><CssParameter name="fill-opacity">0.36</CssParameter></Fill><Stroke><CssParameter name="stroke">#8bc9ec</CssParameter><CssParameter name="stroke-width">0.5</CssParameter></Stroke></PolygonSymbolizer>
        </Rule>
        <Rule>
          <Name>level_2</Name><Title>2级 中</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>level_cd</ogc:PropertyName><ogc:Literal>2</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PolygonSymbolizer><Fill><CssParameter name="fill">#f3d34a</CssParameter><CssParameter name="fill-opacity">0.36</CssParameter></Fill><Stroke><CssParameter name="stroke">#fff1a0</CssParameter><CssParameter name="stroke-width">0.5</CssParameter></Stroke></PolygonSymbolizer>
        </Rule>
        <Rule>
          <Name>level_3</Name><Title>3级 较高</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>level_cd</ogc:PropertyName><ogc:Literal>3</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PolygonSymbolizer><Fill><CssParameter name="fill">#ff9f43</CssParameter><CssParameter name="fill-opacity">0.42</CssParameter></Fill><Stroke><CssParameter name="stroke">#ffe0b8</CssParameter><CssParameter name="stroke-width">0.6</CssParameter></Stroke></PolygonSymbolizer>
        </Rule>
        <Rule>
          <Name>level_4</Name><Title>4级 极高</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>level_cd</ogc:PropertyName><ogc:Literal>4</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PolygonSymbolizer><Fill><CssParameter name="fill">#ff4d4f</CssParameter><CssParameter name="fill-opacity">0.48</CssParameter></Fill><Stroke><CssParameter name="stroke">#ffd4d4</CssParameter><CssParameter name="stroke-width">0.7</CssParameter></Stroke></PolygonSymbolizer>
        </Rule>
        <Rule>
          <Name>other</Name><Title>其他</Title><ElseFilter/>
          <PolygonSymbolizer><Fill><CssParameter name="fill">#7c93a8</CssParameter><CssParameter name="fill-opacity">0.15</CssParameter></Fill><Stroke><CssParameter name="stroke">#93a9ba</CssParameter><CssParameter name="stroke-width">0.4</CssParameter></Stroke></PolygonSymbolizer>
        </Rule>
      </FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>