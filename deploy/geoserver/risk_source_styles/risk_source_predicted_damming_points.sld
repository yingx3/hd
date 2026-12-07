<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld" xmlns:ogc="http://www.opengis.net/ogc">
  <NamedLayer>
    <Name>predicted_damming_points_44</Name>
    <UserStyle>
      <Name>risk_source_predicted_damming_points</Name>
      <Title>44处预测堵江点</Title>
      <FeatureTypeStyle>
        <Rule>
          <Name>grade_I</Name><Title>Ⅰ级 高</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>haz_lvl</ogc:PropertyName><ogc:Literal>I</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PointSymbolizer><Graphic><Mark><WellKnownName>circle</WellKnownName><Fill><CssParameter name="fill">#ff4d4f</CssParameter></Fill><Stroke><CssParameter name="stroke">#ffe8e8</CssParameter><CssParameter name="stroke-width">1.5</CssParameter></Stroke></Mark><Size>14</Size></Graphic></PointSymbolizer>
        </Rule>
        <Rule>
          <Name>grade_II</Name><Title>Ⅱ级 较高</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>haz_lvl</ogc:PropertyName><ogc:Literal>II</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PointSymbolizer><Graphic><Mark><WellKnownName>circle</WellKnownName><Fill><CssParameter name="fill">#ff9f43</CssParameter></Fill><Stroke><CssParameter name="stroke">#fff2df</CssParameter><CssParameter name="stroke-width">1.4</CssParameter></Stroke></Mark><Size>12</Size></Graphic></PointSymbolizer>
        </Rule>
        <Rule>
          <Name>grade_III</Name><Title>Ⅲ级 中</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>haz_lvl</ogc:PropertyName><ogc:Literal>III</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PointSymbolizer><Graphic><Mark><WellKnownName>circle</WellKnownName><Fill><CssParameter name="fill">#f3d34a</CssParameter></Fill><Stroke><CssParameter name="stroke">#fff9c7</CssParameter><CssParameter name="stroke-width">1.2</CssParameter></Stroke></Mark><Size>11</Size></Graphic></PointSymbolizer>
        </Rule>
        <Rule>
          <Name>grade_IV</Name><Title>Ⅳ级 低</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>haz_lvl</ogc:PropertyName><ogc:Literal>IV</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PointSymbolizer><Graphic><Mark><WellKnownName>circle</WellKnownName><Fill><CssParameter name="fill">#27c9a5</CssParameter></Fill><Stroke><CssParameter name="stroke">#d8fff5</CssParameter><CssParameter name="stroke-width">1.1</CssParameter></Stroke></Mark><Size>10</Size></Graphic></PointSymbolizer>
        </Rule>
        <Rule>
          <Name>labels</Name><Title>预测点编号</Title>
          <MinScaleDenominator>700000</MinScaleDenominator>
          <TextSymbolizer><Label><ogc:PropertyName>basin_code</ogc:PropertyName></Label><Font><CssParameter name="font-family">Microsoft YaHei</CssParameter><CssParameter name="font-size">10</CssParameter><CssParameter name="font-style">normal</CssParameter></Font><LabelPlacement><PointPlacement><AnchorPoint><AnchorPointX>0.5</AnchorPointX><AnchorPointY>1.5</AnchorPointY></AnchorPoint><Displacement><DisplacementX>0</DisplacementX><DisplacementY>-8</DisplacementY></Displacement></PointPlacement></LabelPlacement><Halo><Radius>2</Radius><Fill><CssParameter name="fill">#041022</CssParameter><CssParameter name="fill-opacity">0.85</CssParameter></Fill></Halo><Fill><CssParameter name="fill">#f5fbff</CssParameter></Fill><VendorOption name="conflictResolution">true</VendorOption><VendorOption name="spaceAround">6</VendorOption></TextSymbolizer>
        </Rule>
      </FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>