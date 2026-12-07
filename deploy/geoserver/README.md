# 灾害链风险源判识 GeoServer 接入

本目录保存“灾害链风险源判识_平台交付总包_202612”接入平台所需的 GeoServer 样式。

## 工作区与图层

- GeoServer 工作区：`ZHLXT_RISK`
- 已发布图层：17 套矢量、11 景栅格，共 28 个新图层
- 前端配置：`E:\Projects\ZHLXT\demo\src\config\riskSourceCatalog.js`
- WMS：`/geoserver/ZHLXT_RISK/wms`
- WFS：`/geoserver/ZHLXT_RISK/ows`

## 配色与图例

28 个新图层全部使用平台统一的深蓝—青色系，并对风险等级使用青蓝、琥珀、橙红和洋红作为强调色，不再使用 GeoServer 默认黑白样式。

- 栅格：高程、坡度、坡向、TWI、断层密度、PGA、FVC、岩体类型、年降水量、滑坡易发性等均配置连续色带或离散色带。
- 点图层：历史滑坡、崩塌、泥石流、沟口、汇入口、预测堵江点和隐伏风险源使用不同颜色与尺寸。
- 线图层：受纳干流、区域水系、主沟道、研究区边界和隐伏轮廓使用青色、蓝色、黄色和橙色描边。
- 面图层：冰湖、沟谷流域、堵江评价面和构造靶区使用半透明彩色填充。

样式清单位于 `risk_source_styles/manifest.csv`，前端每个图层的图例配置位于 `riskSourceCatalog.js` 的 `legend` 字段。

## 重新生成并发布样式

如需调整统一色系，先修改：

```powershell
.\scripts\generate_risk_source_styles.ps1
```

然后发布到本机 GeoServer：

```powershell
.\scripts\deploy_risk_source_geoserver.ps1
```

默认连接 `http://localhost:8090/geoserver`，账号 `admin / geoserver`。如地址或账号不同：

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