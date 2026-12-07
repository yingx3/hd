<?xml version="1.0" encoding="UTF-8"?>
<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld" xmlns:ogc="http://www.opengis.net/ogc" xmlns:xlink="http://www.w3.org/1999/xlink">
  <NamedLayer>
    <Name>damming_assessment_601</Name>
    <UserStyle>
      <Name>risk_source_damming_assessment</Name>
      <Title>601条沟谷堵江评价与分级</Title>
      <Abstract>Ⅰ级红色、Ⅱ级橙色、Ⅲ级黄色、Ⅳ级青绿色，未评价沟谷透明灰。</Abstract>
      <FeatureTypeStyle>
        <Rule>
          <Name>grade_I</Name><Title>Ⅰ级 高</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>haz_lvl</ogc:PropertyName><ogc:Literal>I</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PolygonSymbolizer><Fill><CssParameter name="fill">#ff4d4f</CssParameter><CssParameter name="fill-opacity">0.72</CssParameter></Fill><Stroke><CssParameter name="stroke">#ffd4d4</CssParameter><CssParameter name="stroke-width">0.8</CssParameter></Stroke></PolygonSymbolizer>
        </Rule>
        <Rule>
          <Name>grade_II</Name><Title>Ⅱ级 较高</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>haz_lvl</ogc:PropertyName><ogc:Literal>II</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PolygonSymbolizer><Fill><CssParameter name="fill">#ff9f43</CssParameter><CssParameter name="fill-opacity">0.68</CssParameter></Fill><Stroke><CssParameter name="stroke">#ffe0b8</CssParameter><CssParameter name="stroke-width">0.7</CssParameter></Stroke></PolygonSymbolizer>
        </Rule>
        <Rule>
          <Name>grade_III</Name><Title>Ⅲ级 中</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>haz_lvl</ogc:PropertyName><ogc:Literal>III</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PolygonSymbolizer><Fill><CssParameter name="fill">#f3d34a</CssParameter><CssParameter name="fill-opacity">0.58</CssParameter></Fill><Stroke><CssParameter name="stroke">#fff3ad</CssParameter><CssParameter name="stroke-width">0.6</CssParameter></Stroke></PolygonSymbolizer>
        </Rule>
        <Rule>
          <Name>grade_IV</Name><Title>Ⅳ级 低</Title>
          <ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>haz_lvl</ogc:PropertyName><ogc:Literal>IV</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>
          <PolygonSymbolizer><Fill><CssParameter name="fill">#27c9a5</CssParameter><CssParameter name="fill-opacity">0.46</CssParameter></Fill><Stroke><CssParameter name="stroke">#9cf1dd</CssParameter><CssParameter name="stroke-width">0.45</CssParameter></Stroke></PolygonSymbolizer>
        </Rule>
        <Rule>
          <Name>not_assessed</Name><Title>未参与评价</Title>
          <ElseFilter/>
          <PolygonSymbolizer><Fill><CssParameter name="fill">#7c93a8</CssParameter><CssParameter name="fill-opacity">0.12</CssParameter></Fill><Stroke><CssParameter name="stroke">#93a9ba</CssParameter><CssParameter name="stroke-width">0.35</CssParameter><CssParameter name="stroke-dasharray">2 3</CssParameter></Stroke></PolygonSymbolizer>
        </Rule>
      </FeatureTypeStyle>
    </UserStyle>
  </NamedLayer>
</StyledLayerDescriptor>