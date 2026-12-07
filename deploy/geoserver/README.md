# 灾害链风险源判识 GeoServer 接入

本目录保存“灾害链风险源判识_平台交付总包_202612”接入平台所需的 GeoServer 样式。

## 工作区与图层

- GeoServer 工作区：`ZHLXT_RISK`
- 已发布图层：17 套矢量、11 景栅格
- 前端配置：`E:\Projects\ZHLXT\demo\src\config\riskSourceCatalog.js`
- WMS：`/geoserver/ZHLXT_RISK/wms`
- WFS：`/geoserver/ZHLXT_RISK/ows`

## 已发布业务样式

| 样式文件 | 默认应用图层 | 说明 |
| --- | --- | --- |
| `risk_source_damming_assessment.sld` | `damming_assessment_601` | Ⅰ–Ⅳ级堵江评价面，未评价沟谷透明灰 |
| `risk_source_predicted_damming_points.sld` | `predicted_damming_points_44` | 44处预测堵江点分级符号与大比例尺编号 |
| `risk_source_landslide_susceptibility.sld` | `landslide_susceptibility_5class` | 1–5级离散易发性色带 |
| `risk_source_tectonic_fault_zoning.sld` | `tectonic_fault_zoning_4lvl` | 1–4级构造—断裂靶区配色 |
| `risk_source_hidden_landslide_outline.sld` | `hidden_damming_landslides_lines_7` | 隐伏型滑坡轮廓高亮虚线 |
| `risk_source_hidden_debris_flow_outline.sld` | `hidden_damming_debris_flows_lines_2` | 隐伏型冰川泥石流轮廓高亮虚线 |

## 重新发布样式

默认连接本机 `http://localhost:8090/geoserver`，账号 `admin / geoserver`：

```powershell
.\scripts\deploy_risk_source_geoserver.ps1
```

如 GeoServer 地址或账号不同：

```powershell
.\scripts\deploy_risk_source_geoserver.ps1 `
  -GeoServerUrl 'http://host:8090/geoserver' `
  -User 'admin' `
  -Password 'your-password'
```

## 静态资源

Nginx 根目录 `html/risk_source` 需包含：

- `media/damming_concept_images`：44 张高清概念图
- `media/damming_concept_thumbnails`：44 张轻量预览图
- `rules`：模型规则表、44点清单、历史堵江核对表、分级阈值等 CSV

开发环境由 `vite.config.js` 的 `/risk_source` 代理到 `http://localhost:8086`。