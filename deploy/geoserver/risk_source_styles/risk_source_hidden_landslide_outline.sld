<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">
  <NamedLayer>
    <Name>hidden_damming_landslides_lines_7</Name>
    <UserStyle>
      <Name>risk_source_hidden_landslide_outline</Name>
      <Title>7处隐伏型滑坡轮廓线</Title>
      <FeatureTypeStyle>
        <Rule>
          <Name>outline</Name><Title>隐伏型滑坡轮廓</Title>
          <LineSymbolizer><Stroke><CssParameter name="stroke">#ff8a65</CssParameter><CssParameter name="stroke-width">3</CssParameter><CssParameter name="stroke-dasharray">8 5</CssParameter><CssParameter name="stroke-linecap">round</CssParameter></Stroke></LineSymbolizer>
        </Rule>
        <Rule>
          <Name>labels</Name><Title>名称</Title><MinScaleDenominator>800000</MinScaleDenominator>
          <TextSymbolizer><Label><ogc:PropertyName xmlns:ogc="http://www.opengis.net/ogc">name</ogc:PropertyName></Label><Font><CssParameter name="font-family">Microsoft YaHei</CssParameter><CssParameter name="font-size">11</CssParameter><CssParameter name="font-weight">bold</CssParameter></Font><LabelPlacement><LinePlacement><PerpendicularOffset>8</PerpendicularOffset></LinePlacement></LabelPlacement><Halo><Radius>2</Radius><Fill><CssParameter name="fill">#041022</CssParameter><CssParameter name="fill-opacity">0.9</CssParameter></Fill></Halo><Fill><CssParameter name="fill">#ffd9cc</CssParameter></Fill><VendorOption name="repeat">220</VendorOption><VendorOption name="conflictResolution">true</VendorOption></TextSymbolizer>
        </Rule>
      </FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>