<?xml version="1.0" encoding="UTF-8"?>
<sld:StyledLayerDescriptor version="1.0.0"
  xmlns:sld="http://www.opengis.net/sld"
  xmlns:ogc="http://www.opengis.net/ogc"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xsi:schemaLocation="http://www.opengis.net/sld http://schemas.opengis.net/sld/1.0.0/StyledLayerDescriptor.xsd">
  <sld:NamedLayer>
    <sld:Name>linzhi_population_risk_result</sld:Name>
    <sld:UserStyle>
      <sld:Name>pop_risk_result_5class</sld:Name>
      <sld:Title>林芝人口风险评估五级分级</sld:Title>
      <sld:FeatureTypeStyle>
        <sld:Rule>
          <sld:Name>population_risk_5class</sld:Name>
          <sld:RasterSymbolizer>
            <sld:ColorMap type="intervals">
              <sld:ColorMapEntry color="#000000" quantity="-3.402823E38" label="NoData" opacity="0"/>
              <sld:ColorMapEntry color="#eee400" quantity="0.001" label="低风险（0-0.001）" opacity="0.82"/>
              <sld:ColorMapEntry color="#f3c700" quantity="1" label="中低风险（0.001-1）" opacity="0.82"/>
              <sld:ColorMapEntry color="#eea200" quantity="5" label="中风险（1-5）" opacity="0.82"/>
              <sld:ColorMapEntry color="#f08200" quantity="10" label="中高风险（5-10）" opacity="0.82"/>
              <sld:ColorMapEntry color="#f34a00" quantity="3.402823E38" label="高风险（>10）" opacity="0.82"/>
            </sld:ColorMap>
          </sld:RasterSymbolizer>
        </sld:Rule>
      </sld:FeatureTypeStyle>
    </sld:UserStyle>
  </sld:NamedLayer>
</sld:StyledLayerDescriptor>
