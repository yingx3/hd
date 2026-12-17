from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

DEFAULT_SOURCE = Path(r"E:\Projects\ZHLXT\算法\冰岩崩滑坡四步判识模型_平台交付包_202612\01_平台接入成果_EPSG4326")
DEFAULT_OUT = Path(r"E:\Projects\ZHLXT\demo\src\config\iceRockRiskMetadata.js")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def clean(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def scalar(value: object):
    text = clean(value)
    if text is None:
        return None
    try:
        number = float(text)
    except ValueError:
        return text
    if not math.isfinite(number):
        return None
    if number.is_integer():
        return int(number)
    return number


def raster_entry(
    title: str,
    unit: str,
    minimum: float,
    maximum: float,
    nodata: float,
    description: str,
    *,
    source: str = "",
    categories: dict[str, str] | None = None,
) -> dict:
    result = {
        "title": title,
        "unit": unit or "无量纲",
        "min": minimum,
        "max": maximum,
        "nodata": nodata,
        "description": description,
    }
    if source:
        result["source"] = source
    if categories:
        result["categories"] = categories
    return result


def build_metadata(source_root: Path) -> dict:
    raster_csv = source_root / "01_新增孕灾背景与冰川流速栅格" / "新增栅格元数据清单_9景.csv"
    raster_metadata: dict[str, dict] = {}
    for row in read_csv(raster_csv):
        layer = Path(row["标准化文件名"]).stem
        unit = clean(row["单位"]) or "无量纲"
        description = clean(row["说明"]) or ""
        if layer == "uplift_zone_code":
            unit = "编码"
        elif layer == "human_influence_hii":
            unit = "指数"
            description = f"{description}；取值范围 0–20" if description else "取值范围 0–20"
        raster_metadata[layer] = raster_entry(
            clean(row["中文名称"]) or layer,
            unit,
            float(row["有效最小值"]),
            float(row["有效最大值"]),
            float(row["NoData"]),
            description,
            source=f"原始文件：{clean(row['原始文件名'])}；坐标系：{clean(row['原坐标系'])} → {clean(row['目标坐标系'])}",
        )

    raster_metadata["uplift_zone_code"]["categories"] = {
        "1": "弱/非隆升区",
        "2": "强隆升区",
    }
    raster_metadata["slope_landslide_susc_3lvl"] = raster_entry(
        "斜坡单元滑坡易发性（3级）",
        "等级",
        1,
        3,
        0,
        "基于 10,604 个斜坡单元生成的滑坡易发性三级栅格：1=低易发，2=中易发，3=高易发；0 为 NoData。",
        categories={"1": "低易发", "2": "中易发", "3": "高易发"},
    )
    raster_metadata["ice_rock_avalanche_zones_code"] = raster_entry(
        "冰岩崩风险区编码栅格",
        "编码",
        0,
        4,
        255,
        "冰岩崩风险区判定编码：0=未入选，1=自动筛选(92)，2=历史补入(7)，3=自动且历史重合(2)，4=高易发有冰缺流速(46)；255 为 NoData。",
        categories={
            "0": "未入选",
            "1": "自动筛选",
            "2": "历史补入",
            "3": "自动且历史重合",
            "4": "高易发有冰缺流速",
        },
    )

    field_labels: dict[str, dict[str, str]] = {
        "slope_units_10604": {
            "su_id": "斜坡单元编号 SU_ID",
            "area_km2": "斜坡单元面积（km²）",
            "susc_lvl": "滑坡易发等级代码（1=低/2=中/3=高）",
            "susc_cn": "滑坡易发等级",
            "ice_code": "冰岩崩风险区代码",
            "ice_cn": "冰岩崩风险区类别",
        },
        "ice_rock_avalanche_zones_101": {
            "su_id": "斜坡单元编号 SU_ID",
            "area_km2": "单元面积（km²）",
            "susc_lvl": "滑坡易发等级代码（1=低/2=中/3=高）",
            "susc_cn": "滑坡易发等级",
            "n_ice": "冰川像元数（50 m）",
            "n_speed": "有效流速像元数（50 m）",
            "v_mean": "冰川平均流速（m/a）",
            "v_max": "冰川最大流速（m/a）",
            "hist_n": "历史冰岩崩记录数（条）",
            "limit_v": "流速下限阈值（m/a）",
            "pass_v": "是否达流速阈值（0=否/1=是）",
            "auto_flag": "是否自动筛选入选（0=否/1=是）",
            "ice_code": "冰岩崩风险区代码",
            "ice_cn": "冰岩崩风险区类别",
            "steep_patch_id": "代表陡斑编号",
            "src_max_v_x_utm46n": "源斑最大流速点 X（UTM 46N，m）",
            "src_max_v_y_utm46n": "源斑最大流速点 Y（UTM 46N，m）",
            "src_patch_v_max": "代表源斑最大流速（m/a）",
            "src_patch_area_km2": "陡坡源斑面积（km²）",
            "rear_catchment_area_km2": "后端汇水面积（km²）",
            "rear_gentle_total_km2": "后端缓坡总面积（km²）",
            "rear_gentle_max_patch_km2": "后端最大连片缓坡面积（km²）",
            "rear_catchment_ratio": "后端汇水面积比",
            "has_continuous_gentle": "具备连续缓坡（≥1 ha，0=否/1=是）",
            "rear_ratio_gt4": "后端汇水面积比 > 4（0=否/1=是）",
        },
        "historical_ice_rock_events_11": {
            "ira_id": "历史冰岩崩编号",
            "orig_id": "原编录 ID",
            "su_id": "所在斜坡单元 SU_ID",
            "name_en": "地点名称",
            "haz_type": "灾害类型",
            "ev_date": "发生时间",
            "src_vol_m": "文献源体积（百万 m³）",
            "cascade": "链式过程",
            "v_max_ma": "冰川最大流速（m/a）",
            "susc_lvl": "滑坡易发等级代码（1=低/2=中/3=高）",
            "ice_code": "风险区代码",
            "lon": "经度（°E）",
            "lat": "纬度（°N）",
            "susc_cn": "滑坡易发等级",
            "ice_cn": "风险区类别",
            "auto_selected_cn": "是否自动入选",
            "trigger_factors": "诱发因素",
        },
        "glacier_inventory_study_area": {
            "glims_id": "GLIMS 冰川编号",
            "fcgi_id": "第二次中国冰川编目编号 FCGI",
            "glc_name": "冰川名称",
            "area_km2": "冰川面积（km²）",
            "elev_max": "最高高程（m）",
            "elev_min": "最低高程（m）",
            "elev_mean": "平均高程（m）",
            "slp_mean": "平均坡度（°）",
        },
        "risk_sources_and_review_pts_20": {
            "pt_id": "点位编号 PT_ID",
            "su_id": "所属斜坡单元 SU_ID",
            "ref_id": "跨批关联主键",
            "name": "风险源名称",
            "orig_type": "原始风险源类型",
            "type_cn": "风险源类型",
            "origin": "来源代码",
            "origin_cn": "点位来源",
            "auto_flag": "是否自动筛选入选（0=否/1=是）",
            "v_max": "冰川最大流速（m/a）",
            "rear_rat": "后端汇水面积比",
            "has_flat": "具备后端连续缓坡（0=否/1=是）",
            "r_gt4": "汇水面积比 > 4（0=否/1=是）",
            "lon": "经度（°E）",
            "lat": "纬度（°N）",
            "vol_m3": "第五步待填体积（m³）",
            "q_m3s": "第五步待填流量（m³/s）",
            "origin_category": "来源类别",
            "time_or_source_note": "时间或来源说明",
            "ref_volume_10k_m3": "参考失稳体积（万 m³）",
            "ref_volume_m3": "参考失稳体积（m³）",
            "ref_volume_source": "参考体积来源说明",
        },
        "review_targets_evidence_2": {
            "su_id": "斜坡单元编号 SU_ID",
            "unit_code": "核查单元编号",
            "evid_type": "地形证据类型代码",
            "evid_cn": "地形证据名称",
            "evid_desc": "地形证据说明",
            "area_km2": "证据区面积（km²）",
            "src_km2": "陡坡源斑面积（km²）",
            "rear_km2": "后端汇水区面积（km²）",
            "flat_km2": "后端缓坡面积（km²）",
            "ratio": "后端汇水面积比",
            "v_max_ma": "冰川最大流速（m/a）",
        },
    }

    value_labels = {
        "slope_units_10604": {
            "susc_lvl": {"1": "低易发", "2": "中易发", "3": "高易发"},
            "ice_code": {
                "0": "未入选",
                "1": "自动筛选",
                "2": "历史补入",
                "3": "自动且历史重合",
                "4": "高易发有冰缺流速",
            },
        },
        "ice_rock_avalanche_zones_101": {
            "susc_lvl": {"1": "低易发", "2": "中易发", "3": "高易发"},
            "ice_code": {"1": "自动筛选", "2": "历史补入", "3": "自动且历史重合"},
            "pass_v": {"0": "否", "1": "是"},
            "auto_flag": {"0": "否", "1": "是"},
            "has_continuous_gentle": {"0": "否", "1": "是"},
            "rear_ratio_gt4": {"0": "否", "1": "是"},
        },
        "historical_ice_rock_events_11": {
            "susc_lvl": {"1": "低易发", "2": "中易发", "3": "高易发"},
            "ice_code": {"2": "历史补入", "3": "自动且历史重合"},
        },
        "risk_sources_and_review_pts_20": {
            "auto_flag": {"0": "否", "1": "是"},
            "has_flat": {"0": "否", "1": "是"},
            "r_gt4": {"0": "否", "1": "是"},
        },
        "review_targets_evidence_2": {
            "evid_type": {
                "source_patch": "陡坡源斑",
                "rear_catch": "后端汇水",
                "rear_gentle": "后端缓坡",
            },
        },
    }

    supplemental: dict[str, dict] = {}

    point_check_csv = source_root / "04_步骤四_后端汇水核查与20处风险源点" / "点尺度逐单元核查_101条.csv"
    extra_101 = {
        "代表陡斑编号": "steep_patch_id",
        "源斑最大流速点X_UTM46N": "src_max_v_x_utm46n",
        "源斑最大流速点Y_UTM46N": "src_max_v_y_utm46n",
        "代表源斑最大流速_m每a": "src_patch_v_max",
        "陡坡源斑面积_km2": "src_patch_area_km2",
        "后端汇水面积_km2": "rear_catchment_area_km2",
        "后端缓坡总面积_km2": "rear_gentle_total_km2",
        "后端最大连片缓坡面积_km2": "rear_gentle_max_patch_km2",
        "后端汇水面积比": "rear_catchment_ratio",
        "具备连续缓坡_≥1ha": "has_continuous_gentle",
        "汇水面积比大于4": "rear_ratio_gt4",
    }
    records_101 = {}
    for row in read_csv(point_check_csv):
        key = clean(row["斜坡单元编号_SU_ID"])
        if not key:
            continue
        record = {target: scalar(row.get(src)) for src, target in extra_101.items()}
        record = {k: v for k, v in record.items() if v is not None}
        if record:
            records_101[key] = record
    supplemental["ice_rock_avalanche_zones_101"] = {"keyField": "su_id", "records": records_101}

    hist_csv = source_root / "03_步骤三_冰岩崩风险区_101单元" / "历史冰岩崩核对表_11条.csv"
    records_hist = {}
    for row in read_csv(hist_csv):
        key = clean(row["历史冰岩崩编号"])
        if not key:
            continue
        susc = clean(row["滑坡易发等级代码"])
        risk_code = clean(row["风险区代码"])
        record = {
            "susc_cn": {"1": "低易发", "2": "中易发", "3": "高易发"}.get(susc or "", susc),
            "ice_cn": {"2": "历史补入", "3": "自动且历史重合"}.get(risk_code or "", risk_code),
            "auto_selected_cn": clean(row["是否自动入选"]),
            "trigger_factors": clean(row["诱发因素"]),
        }
        record = {k: v for k, v in record.items() if v is not None}
        if record:
            records_hist[key] = record
    supplemental["historical_ice_rock_events_11"] = {"keyField": "ira_id", "records": records_hist}

    point20_csv = source_root / "04_步骤四_后端汇水核查与20处风险源点" / "风险源与待核查点属性总表_20处.csv"
    extra_20 = {
        "来源类别": ("origin_category", False),
        "时间或来源说明": ("time_or_source_note", False),
        "参考失稳体积_万m3": ("ref_volume_10k_m3", True),
        "参考失稳体积_m3": ("ref_volume_m3", True),
        "参考体积来源说明": ("ref_volume_source", False),
    }
    records_20 = {}
    for row in read_csv(point20_csv):
        key = clean(row["点位编号_PT_ID"])
        if not key:
            continue
        record = {}
        for source_col, (target, numeric) in extra_20.items():
            value = scalar(row.get(source_col)) if numeric else clean(row.get(source_col))
            if value is not None:
                record[target] = value
        if record:
            records_20[key] = record
    supplemental["risk_sources_and_review_pts_20"] = {"keyField": "pt_id", "records": records_20}

    layer_meta = {
        "slope_units_10604": {
            "title": "斜坡单元",
            "description": "全区 10,604 个斜坡单元，字段释义来自配套《SHP字段对照表.csv》。",
        },
        "ice_rock_avalanche_zones_101": {
            "title": "冰岩崩风险区",
            "description": "步骤三识别出的 101 个冰岩崩风险单元，并补充展示《点尺度逐单元核查_101条.csv》中的源斑与后端汇水指标。",
        },
        "historical_ice_rock_events_11": {
            "title": "历史冰岩崩事件",
            "description": "11 处历史冰岩崩/岩崩记录，并补充展示《历史冰岩崩核对表_11条.csv》中的诱发因素。",
        },
        "glacier_inventory_study_area": {
            "title": "研究区冰川编目",
            "description": "研究区裁剪的 3,126 条第二次中国冰川编目记录。",
        },
        "risk_sources_and_review_pts_20": {
            "title": "风险源与待核查点",
            "description": "20 处风险源与待核查点，并补充展示《风险源与待核查点属性总表_20处.csv》中的来源和参考体积信息。",
        },
        "review_targets_evidence_2": {
            "title": "后端汇水核查地形证据",
            "description": "SU_5863 与 SU_7478 两处重点核查单元的陡坡源斑、后端汇水和后端缓坡地形证据。",
        },
    }

    return {
        "raster": raster_metadata,
        "fieldLabels": field_labels,
        "valueLabels": value_labels,
        "supplemental": supplemental,
        "layerMeta": layer_meta,
        "pendingFields": {
            "risk_sources_and_review_pts_20": {
                "vol_m3": "待第五步填写",
                "q_m3s": "待第五步填写",
            }
        },
    }


def render_js(metadata: dict) -> str:
    def dump(name: str, value: object) -> str:
        return f"export const {name} = {json.dumps(value, ensure_ascii=False, indent=2)}\n"

    return "\n".join(
        [
            "// 本文件由 backend/scripts/generate_ice_rock_risk_metadata.py 根据交付包 CSV 生成，请勿手工修改。",
            dump("ICE_ROCK_RASTER_METADATA", metadata["raster"]).rstrip(),
            "",
            dump("ICE_ROCK_LAYER_FIELD_LABELS", metadata["fieldLabels"]).rstrip(),
            "",
            dump("ICE_ROCK_VALUE_LABELS", metadata["valueLabels"]).rstrip(),
            "",
            dump("ICE_ROCK_SUPPLEMENTAL_RECORDS", metadata["supplemental"]).rstrip(),
            "",
            dump("ICE_ROCK_VECTOR_LAYER_META", metadata["layerMeta"]).rstrip(),
            "",
            dump("ICE_ROCK_PENDING_FIELDS", metadata["pendingFields"]).rstrip(),
            "",
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    metadata = build_metadata(args.source)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_js(metadata), encoding="utf-8", newline="\n")
    print(f"Wrote {args.out} ({args.out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()