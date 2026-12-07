<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld">
  <NamedLayer>
    <Name>landslide_susceptibility_5class</Name>
    <UserStyle>
      <Name>risk_source_landslide_susceptibility</Name>
      <Title>区域滑坡易发性 5 级</Title>
      <FeatureTypeStyle>
        <Rule>
          <RasterSymbolizer>
            <Opacity>0.72</Opacity>
            <ColorMap type="values">
              <ColorMapEntry color="#000000" quantity="0" opacity="0" label="NoData"/>
              <ColorMapEntry color="#2c7bb6" quantity="1" label="低"/>
              <ColorMapEntry color="#77bfd8" quantity="2" label="较低"/>
              <ColorMapEntry color="#f3d34a" quantity="3" label="中"/>
              <ColorMapEntry color="#ff9f43" quantity="4" label="较高"/>
              <ColorMapEntry color="#ff4d4f" quantity="5" label="高"/>
            </ColorMap>
          </RasterSymbolizer>
        </Rule>
      </FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>