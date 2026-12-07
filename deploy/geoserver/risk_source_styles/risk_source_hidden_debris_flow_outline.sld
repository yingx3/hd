<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">
  <NamedLayer>
    <Name>hidden_damming_debris_flows_lines_2</Name>
    <UserStyle>
      <Name>risk_source_hidden_debris_flow_outline</Name>
      <Title>2处隐伏型堵江冰川泥石流轮廓线</Title>
      <FeatureTypeStyle>
        <Rule>
          <Name>outline</Name><Title>隐伏型冰川泥石流轮廓</Title>
          <LineSymbolizer><Stroke><CssParameter name="stroke">#38e1ff</CssParameter><CssParameter name="stroke-width">3</CssParameter><CssParameter name="stroke-dasharray">9 5</CssParameter><CssParameter name="stroke-linecap">round</CssParameter></Stroke></LineSymbolizer>
        </Rule>
        <Rule>
          <Name>labels</Name><Title>名称</Title><MinScaleDenominator>800000</MinScaleDenominator>
          <TextSymbolizer><Label><ogc:PropertyName xmlns:ogc="http://www.opengis.net/ogc">name</ogc:PropertyName></Label><Font><CssParameter name="font-family">Microsoft YaHei</CssParameter><CssParameter name="font-size">11</CssParameter><CssParameter name="font-weight">bold</CssParameter></Font><LabelPlacement><LinePlacement><PerpendicularOffset>8</PerpendicularOffset></LinePlacement></LabelPlacement><Halo><Radius>2</Radius><Fill><CssParameter name="fill">#041022</CssParameter><CssParameter name="fill-opacity">0.9</CssParameter></Fill></Halo><Fill><CssParameter name="fill">#c8f7ff</CssParameter></Fill><VendorOption name="repeat">220</VendorOption><VendorOption name="conflictResolution">true</VendorOption></TextSymbolizer>
        </Rule>
      </FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>