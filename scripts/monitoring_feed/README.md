# 监测设备数据采集与平台格式转换

这套脚本负责 **从现网数据源取数 → 归一化处理 → 输出平台可直接消费的文件**。常驻模式还会自动启动数据库维护任务，同步历史表并执行 7 天清理。平台 `server.js` 默认会自动启动常驻采集服务。

## 1. 运行方式

### 随平台 Node 服务自动启动（推荐）

在 `E:\Projects\ZHLXT\demo` 下正常启动：

```powershell
node .\src\node\server.js
```

`server.js` 会自动拉起本目录的 `collect_daemon.py`：

- 采集器异常退出后自动重启（指数退避）
- `server.js` 正常停止时，通过 `collect_daemon.stop` 请求采集器优雅退出，并回收其子进程
- 单实例锁 `collect_daemon.lock` 防止自动启动与手工启动同时运行两个采集器

可设置 `MONITORING_FEED_AUTOSTART=0` 关闭自动启动，改由人工管理采集进程。启动日志统一带 `[monitoring-feed-supervisor]` 前缀。

### 手工运行（调试用）

使用项目自带的 Python 3.11（推荐）：

```powershell
cd E:\Projects\ZHLXT\backend\hd-mao_0322
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect.py
```

正式采集（气象 24h、地震动约 125s = 单通道 30000 点、GNSS 观察 90s）：

```powershell
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect.py --weather-hours 24 --seismic-seconds 125 --gnss-seconds 90 --output-dir data\monitoring_feed
```

快速联调：

```powershell
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect.py --modules all --seismic-seconds 15 --gnss-seconds 20 --output-dir data\monitoring_feed
```

只跑某一类：

```powershell
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect.py --modules weather
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect.py --modules seismic --seismic-seconds 125
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect.py --modules gnss --gnss-seconds 90 --stations ZMN01,ZMN03,ZMN31,ZMN32
```

连续轮询：

```powershell
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect.py --iterations 10 --interval 300
```

## 2. 配置来源

默认从现有监测包读取，不在本仓库复制任何账号/密码：

```text
E:\Projects\ZHLXT\算法\seismic-weather-monitor
  ├─ weather_config.json       SenseCAP CHGS01 凭据
  ├─ seismic_config.json       地震动注册 Key
  └─ rtk_live\
       ├─ stations.json        GNSS 测站、端口、参考坐标
       ├─ conf\rtk_*.conf      NTRIP 连接配置
       └─ rtkrcv\bin\rtkrcv.exe RTK 解算器
```

可用参数或环境变量覆盖：

| 变量 | 说明 |
|---|---|
| `MONITOR_SOURCE_DIR` / `--source-dir` | 监测源目录 |
| `MONITOR_OUTPUT_DIR` / `--output-dir` | 输出目录，默认 `data/monitoring_feed` |
| `SEISMIC_REG_KEY` | 地震动注册 Key |
| `MONITOR_SEISMIC_HOST` / `MONITOR_SEISMIC_PORT` | 地震动 TCP 地址，默认 `61.160.105.26:19091` |
| `MONITOR_SEISMIC_PROJECT` / `MONITOR_SEISMIC_HARVEST_ID` | 地震动注册参数 |
| `MONITOR_RTKRCV_EXE` | 自定义 `rtkrcv.exe` 路径 |

## 3. 输出目录与平台对应关系

```text
data\monitoring_feed\
├─ manifest.json                         本次采集总清单和状态
├─ weather\
│  ├─ weather_ingest.json                POST /weather/ingest 的请求体（可直接提交）
│  ├─ weather_realtime.json              与 GET /weather/realtime 返回结构一致
│  ├─ weather_latest_full.json           CHGS01 全部 8 项最新值（含气压/光照/累计雨量）
│  └─ weather_station.json               平台气象站点参考元数据（ID/经纬度）
├─ seismic\
│  ├─ dzd\
│  │  ├─ wave_X_YYYYMMDD_HHMMSS.csv      平台 /dzd/* 波形文件
│  │  ├─ wave_Y_YYYYMMDD_HHMMSS.csv
│  │  └─ wave_Z_YYYYMMDD_HHMMSS.csv
│  ├─ dzd_files_manifest.json            与 GET /dzd/files 相近的文件清单
│  ├─ dzd-device.json                    当前设备条目（含实时经纬度/高程/最新波形）
│  ├─ dzd-devices.json                   合并后的完整 src/node/dzd-devices.json
│  └─ seismic_status.json                连接状态、包统计、遥测（电压/倾角/4G）
└─ gnss\
   ├─ gnss_history.json                  各站全部历元（含 DE/DN/DU、质量、精度）
   ├─ latest.json                        各站最新历元
   ├─ stations.json                      测站名称与经纬度等参考元数据
   ├─ epochs.csv                         所有测站合并明细 CSV
   └─ displacements\
      ├─ ZMN01_platform.json             GET /search_displ 结构，可直接给平台图表
      ├─ ZMN01_displ.csv                 timestamp,displ（平台位移上传/预测模型格式）
      └─ ...（ZMN03 / ZMN31 / ZMN32 同理）
```

### 3.1 气象（CHGS01）

- 数据源：SenseCAP `view_latest_telemetry_data` + `list_telemetry_data`。
- `weather_ingest.json` 的 `observations` 就是平台 `POST /weather/ingest` 接收的数组，字段映射：

| 平台字段 | SenseCAP 指标 |
|---|---|
| `temperature_c` | `4097` 空气温度 |
| `humidity_pct` | `4098` 空气湿度 |
| `wind_speed_ms` | `4105` 风速 |
| `wind_direction_deg` | `4104` 风向 |
| `precipitation_mm` | `4113` 小时降雨（缺失时回退 `4213`） |
| `raw.measurements` | 全部原始指标（含 `4101` 气压、`4099` 光照、`4213` 累计雨量） |

平台会自动把 `obs_time` 转成 `timestamptz`，主键为 `(station_id, obs_time)`，同名站相同时间会幂等覆盖。

### 3.2 地震动

- 输出 CSV 与 `TCPClient.java` 完全同一格式：

```csv
Timestamp,Direction,Voltage_mV
1797436135500,Z,-0.019670
```

- 文件名匹配平台 `DZD_WAVE_DIR` 规则：`wave_<X|Y|Z>_<UTC>.csv`。
- 后续接入时只需二选一：
  1. 设置平台环境变量 `DZD_WAVE_DIR=<output>\seismic\dzd`；
  2. 或将 `seismic\dzd` 中的文件复制到 `suanfa\dzd\data`。
- 设备配置：
  - `seismic\dzd-device.json` 是本次实测设备 `5200369` 的单设备条目，`waveFile` 优先指向完整的 30000 点文件；后续直接合并进平台 `src/node/dzd-devices.json` 最稳妥。
  - `seismic\dzd-devices.json` 保留了平台现有 5 个设备并更新 `5200369`；如果整文件替换，请确认其他设备的原始演示波形也在 `DZD_WAVE_DIR` 中。
- 125s 采集约为每通道 31250 点，会生成一个 30000 点完整文件 + 一个约 1250 点的尾部文件；Transformer1D 优先使用完整文件，短时间采集的短文件会自动补零。本阶段不会自动替换平台配置。

### 3.3 GNSS

- 每个测站自动启动独立 `rtkrcv.exe`（使用原 `.conf` 和 NTRIP 凭据），同时从 monitor 端口读取 RTKLIB 解算历元；采集结束后自动结束进程并清理临时目录。
- 若平台已有 `rtkrcv` 在运行（原配置的 1244/1246/1247/1248 等 monitor 端口可连），脚本会直接复用其输出，不重复拉起进程。
- 时间同时保留：
  - `time_gpst`：RTKLIB 原始 GPST；
  - `timestamp_utc`：已减 18 秒 GPS-UTC 差后的 UTC，用于平台输出。
- 位移定义：
  - `de_mm` / `dn_mm` / `du_mm`：相对参考基线的东/北/天位移；
  - `displacement` / `horizontal_displacement_mm`：水平位移模长 `sqrt(DE² + DN²)`（mm）。
- `ZMNxx_platform.json` 中每条记录包含 `record_time`、`displacement`，同时附带 `q`、`q_label`、`sigma_2d_mm` 等质量字段；现有平台图表只会用前两个字段，后续接入时可自行过滤 `q == 1`（FIX）以获得更稳定的位移序列。现网短时测试可能全部为 `FLOAT`，这属于 RTK 当前解状态，平台消费前应关注 `q` 和 `sigma`。
- `ZMNxx_displ.csv` 按 UTC 分钟取该分钟最后一个历元，列名 `timestamp,displ`，与平台位移上传/预测模型所需格式一致；格式为 `YYYY-MM-DD HH:MM`（UTC）。

## 4. 安全与限制

- 生成的输出文件不含 NTRIP 密码、SenseCAP Access Key、地震注册 Key；`data/monitoring_feed/` 已加入 `.gitignore`。
- `rtkrcv` 临时配置包含 NTRIP 凭据，只存在于输出目录下的临时 `.rtk_runtime` 子目录，运行结束即清理。
- 气象站硬件约 5 分钟上报一次，脚本会按 5 分钟桶合并 8 项指标；历史窗口最大 24 小时。
- 地震动 TCP / NTRIP / SenseCAP 都可能存在账号并发连接限制；正式接入时建议只保留一套采集服务，由它向平台和其他消费者分发。

## 5. 常驻采集服务（7 天保留）

常驻采集入口：

```text
scripts\monitoring_feed\collect_daemon.py
scripts\monitoring_feed\start_daemon.bat
```

启动方式（推荐双击 `start_daemon.bat`，或执行）：

```powershell
cd E:\Projects\ZHLXT\backend\hd-mao_0322
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect_daemon.py
```

常驻服务运行时：

- 气象：每 60 秒轮询一次 SenseCAP；
- 地震：保持一条长期 TCP 连接，自动重连；每通道累计 30000 点滚动生成波形文件；
- GNSS：四个 `rtkrcv.exe` 常驻，异常自动拉起，持续读取 monitor 流；
- 自动启动 Node 维护进程，将新增数据增量同步到 `monitoring_feed_*` 表；
- 每 10 分钟执行一次 7 天清理：删除过期数据库记录、过期波形文件和过期 JSONL 缓存；
- `monitoring_feed_devices` 设备台账不按 7 天清理。

原来的按轮次采集逻辑仍保留在 `collect.py`，默认行为不变；需要切回一次性/轮次采集时，直接运行原来的 `collect.py` 命令即可，不需要修改代码。

常用参数：

```powershell
# 临时只启动常驻采集，不自动启动数据库维护进程
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect_daemon.py --no-maintenance

# 调整气象轮询间隔
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect_daemon.py --weather-interval 60
```

数据库清理默认保留 7 天，可通过环境变量 `MONITORING_RETENTION_DAYS` 调整。

## 6. 数据库历史表

新增迁移脚本：

```text
E:\Projects\ZHLXT\demo\src\node\migrations\2026-12-17_monitoring_feed_history.sql
```

新增 7 张独立表（含同步游标表），不修改原有 `weather_obs`、`weatherstation`、`dzd_device_data`、`displacement_data`：

| 表名 | 用途 |
|---|---|
| `monitoring_feed_devices` | 6 个新设备注册信息：CHGS01、5200369、ZMN01/ZMN03/ZMN31/ZMN32 |
| `monitoring_feed_weather_history` | CHGS01 气象历史（约 5 分钟一条） |
| `monitoring_feed_seismic_telemetry` | 5200369 遥测历史（电压、倾角、位置、4G 信号等） |
| `monitoring_feed_seismic_waveforms` | 5200369 波形文件历史元数据与统计值 |
| `monitoring_feed_seismic_samples` | 5200369 逐采样点波形历史（数据量较大） |
| `monitoring_feed_gnss_history` | ZMN01/ZMN03/ZMN31/ZMN32 位移历史（每历元一行） |
| `monitoring_feed_ingest_state` | 后台同步任务增量读取 JSONL 的内部游标表 |

同步脚本：

```text
E:\Projects\ZHLXT\demo\src\node\scripts\syncMonitoringFeedToDb.js
```

手动同步当前采集结果：

```powershell
cd E:\Projects\ZHLXT\demo
node .\src\node\scripts\syncMonitoringFeedToDb.js
```

只看建表：

```powershell
node .\src\node\scripts\syncMonitoringFeedToDb.js --schema-only
```

跳过逐采样点波形（只写设备/气象/遥测/波形元数据/GNSS）：

```powershell
node .\src\node\scripts\syncMonitoringFeedToDb.js --skip-samples
```

采集脚本自动同步数据库：

```powershell
cd E:\Projects\ZHLXT\backend\hd-mao_0322
.\scripts\python\python.exe -X utf8 .\scripts\monitoring_feed\collect.py --iterations 10 --interval 300 --sync-db
```

如需节省数据库空间，可追加 `--sync-skip-samples`。

> 一次 125 秒地震动采集约产生 9.3 万条逐采样点记录。长期连续运行建议使用 `--skip-samples` / `--sync-skip-samples`，把原始波形保留在 CSV 文件，数据库只存文件元数据；需要逐点入库时再单独开启。

## 7. 自测

```powershell
.\scripts\python\python.exe -X utf8 -m unittest tests.test_monitoring_feed -v
```