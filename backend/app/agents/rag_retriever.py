"""Structured BM25 + Geometric-Cue CAD Pattern RAG Retriever (Seek-CAD inspired, 10 universal industrial & everyday patterns)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from app.schemas.geometry import ObjectPlan


@dataclass(frozen=True)
class CADPatternEntry:
    name: str
    paradigms: tuple[str, ...]
    title: str
    feature_tags: tuple[str, ...]
    keywords: tuple[str, ...]
    anti_patterns: tuple[str, ...]
    prefers_through_holes: bool = False
    prefers_high_aspect: bool = False


CAD_PATTERN_CATALOG: tuple[CADPatternEntry, ...] = (
    CADPatternEntry(
        name="machined_housing",
        paradigms=("machined_housing", "prismatic_bracket"),
        title="多级机加工壳体/仪表外设外壳（阶梯基座 + 顶部连接器凸台 + 侧面通道孔 + 沉头螺钉孔 + 凹陷视窗）",
        feature_tags=("enclosure", "housing", "stepped_base", "connector_boss", "side_port", "recessed_panel", "counterbore"),
        keywords=(
            "壳体", "外壳", "仪表", "传感器盒", "控制器", "流量计", "编码器", "执行器", "驱动器", "连接器", "视窗", "屏幕", "电源盒", "接口", "机加工",
            "housing", "enclosure", "controller", "meter", "encoder", "actuator", "sensor box", "connector", "m12", "port", "display", "block", "manifold", "valve body", "chassis", "module", "machined",
        ),
        anti_patterns=("loft_freeform", "revolve_sweep", "sweep_handle"),
    ),
    CADPatternEntry(
        name="stepped_shaft_flange",
        paradigms=("stepped_shaft", "revolve_vessel"),
        title="多级阶梯圆柱主体/泵体/传感器/法兰轴（多段同轴圆柱 + 止口法兰 + 键槽外伸轴 + 底脚与径向接口）",
        feature_tags=("coaxial_cylinders", "shaft", "keyway", "flange", "bolt_circle", "radial_port", "mounting_foot", "hex_nut"),
        keywords=(
            "泵", "电机", "马达", "轴", "键槽", "法兰", "止口", "阶梯轴", "接近开关", "圆柱传感器", "螺纹柱", "六角螺母", "接头", "气缸", "阀", "联轴器", "轴承座", "滚轮轴",
            "pump", "motor", "shaft", "keyway", "flange", "collar", "proximity", "sensor", "threaded", "hex nut", "locknut", "cylinder", "pneumatic", "hydraulic", "valve", "coupling", "spindle", "fitting", "nozzle", "connector",
        ),
        anti_patterns=("loft_freeform", "planar_contour_2p5d", "sheet_metal_assembly"),
    ),
    CADPatternEntry(
        name="perforated_plate_clamp",
        paradigms=("planar_2p5d", "prismatic_bracket"),
        title="精密多孔安装法兰板/定位板（中心大通孔 + 内外沉头/贯穿孔阵列 + 外缘倒角）",
        feature_tags=("mounting_plate", "center_bore", "bolt_array", "counterbore", "through_holes", "planar_plate"),
        keywords=(
            "安装板", "定位板", "法兰板", "底板", "多孔板", "沉头孔", "沉孔", "中心孔", "孔阵", "夹板", "转接板", "垫板", "固定板",
            "mounting plate", "adapter plate", "flange plate", "baseplate", "center bore", "counterbore", "countersunk", "bolt pattern", "hole array", "spacer", "shim", "gasket", "plate",
        ),
        anti_patterns=("loft_freeform", "revolve_sweep", "sweep_handle"),
        prefers_through_holes=True,
    ),
    CADPatternEntry(
        name="planar_contour_2p5d",
        paradigms=("planar_2p5d",),
        title="2.5D 扁平对称轮廓拉伸 + 贯通异形孔/圆孔（先合主体再切穿所有孔）",
        feature_tags=("flat_profile", "spline_contour", "through_holes", "symmetric_2d", "stepped_inlay"),
        keywords=(
            "开瓶器", "扳手", "垫片", "钥匙", "挂件", "吊牌", "扁平", "薄片", "2.5d", "卡口", "悬挂孔", "异形板", "连杆片",
            "bottle opener", "opener", "wrench", "spanner", "key", "flat", "paddle", "link", "cutout", "profile",
        ),
        anti_patterns=("revolve_sweep", "loft_freeform", "sweep_handle"),
        prefers_through_holes=True,
        prefers_high_aspect=True,
    ),
    CADPatternEntry(
        name="sheet_metal_assembly",
        paradigms=("sheet_metal_assembly",),
        title="薄金属板折弯与铰链装配体（严格局部坐标系先切孔折弯，再统一旋转装配）",
        feature_tags=("sheet_metal", "bent_flange", "hinge", "local_coords", "tilted_plate", "cutouts"),
        keywords=(
            "手机支架", "平板支架", "电脑支架", "折叠支架", "旋转底座", "转盘", "铰链", "折弯", "承托爪", "背板", "钣金", "笔记本", "翻盖", "折页",
            "phone stand", "tablet stand", "laptop", "hinge", "sheet metal", "swivel", "folding", "bent", "clip", "clasp",
        ),
        anti_patterns=("loft_freeform", "revolve_sweep", "sweep_handle"),
        prefers_through_holes=True,
    ),
    CADPatternEntry(
        name="loft_freeform",
        paradigms=("freeform_shell",),
        title="沿 +Z 水平封闭卵形切片放样流线外壳 + 贴面功能组件（无平切面、无假底板）",
        feature_tags=("loft", "organic_shell", "curved_surface", "surface_probe", "ergonomic"),
        keywords=(
            "鼠标", "流线", "人体工学", "卵形", "鹅卵石", "曲面外壳", "自由曲面", "无线鼠标", "拱背", "滚轮", "手柄", "握把", "流线体",
            "mouse", "ergonomic", "loft", "pebble", "organic", "streamlined", "freeform", "dome", "grip", "curved shell",
        ),
        anti_patterns=("boolean_array", "extrude_shell", "planar_contour_2p5d", "sheet_metal_assembly", "machined_housing"),
    ),
    CADPatternEntry(
        name="sweep_handle",
        paradigms=("revolve_vessel",),
        title="圆环底座 + 弧腹回转器皿 + 双铆钉座与外倾扫掠下垂提环",
        feature_tags=("revolve_body", "sweep_handle", "boss", "mirror_ears", "hollow_vessel"),
        keywords=(
            "火锅", "铜锅", "炭火锅", "烟囱", "提手", "提环", "双耳", "拎环", "茶壶", "马克杯", "锅", "壶",
            "hotpot", "kettle", "mug", "handle", "sweep", "ear", "pot", "pitcher", "teapot",
        ),
        anti_patterns=("boolean_array", "loft_freeform", "planar_contour_2p5d", "machined_housing"),
    ),
    CADPatternEntry(
        name="revolve_sweep",
        paradigms=("revolve_vessel",),
        title="轴对称回转容器（杯/瓶/碗/套筒/端盖，封闭顶盖或平滑内腔）",
        feature_tags=("axisymmetric", "revolve", "hollow_cylinder", "stepped_collar", "vessel"),
        keywords=(
            "保温杯", "水杯", "杯", "瓶", "碗", "罐", "筒", "灯罩", "圆柱", "回转", "套筒", "衬套", "端盖", "帽",
            "thermos", "bottle", "cup", "tumbler", "bowl", "vase", "revolve", "sleeve", "bushing", "cap", "collar", "funnel",
        ),
        anti_patterns=("planar_contour_2p5d", "loft_freeform", "sheet_metal_assembly"),
    ),
    CADPatternEntry(
        name="boolean_array",
        paradigms=("prismatic_bracket",),
        title="L型/角码/法兰连接件 + 加强筋 + 多面孔阵列",
        feature_tags=("l_bracket", "gusset", "rib", "hole_array", "right_angle", "flange"),
        keywords=(
            "角码", "直角支架", "连接件", "加强筋", "多孔", "阵列", "安装孔", "l型", "u型", "夹具", "支座", "托架",
            "bracket", "angle bracket", "gusset", "rib", "array", "pattern", "mount", "clamp", "clevis", "saddle",
        ),
        anti_patterns=("loft_freeform", "sweep_handle"),
        prefers_through_holes=True,
    ),
    CADPatternEntry(
        name="extrude_shell",
        paradigms=("prismatic_bracket",),
        title="棱柱盒体/一体斜托支架/抽壳槽孔",
        feature_tags=("extrude", "shell", "slot", "pocket", "tray", "stand", "organizer"),
        keywords=(
            "收纳盒", "盒子", "槽", "笔筒", "一体托架", "抽壳", "底座", "托盘", "滑轨", "导轨", "卡槽",
            "box", "case", "shell", "tray", "holder", "extrude", "organizer", "slot", "channel", "rail", "guide",
        ),
        anti_patterns=("loft_freeform",),
    ),
)

CATALOG_BY_NAME: dict[str, CADPatternEntry] = {entry.name: entry for entry in CAD_PATTERN_CATALOG}
ALL_PATTERN_NAMES: frozenset[str] = frozenset(CATALOG_BY_NAME.keys())


def _tokenize_bilingual(text: str) -> list[str]:
    """Tokenize mixed Chinese/English technical text into unigrams + CJK 2-grams for BM25 scoring."""
    low = (text or "").lower()
    en_tokens = re.findall(r"[a-z0-9]+(?:_[a-z0-9]+)?", low)
    cjk_runs = re.findall(r"[\u4e00-\u9fff]+", low)
    cjk_tokens: list[str] = []
    for run in cjk_runs:
        if len(run) <= 2:
            cjk_tokens.append(run)
        else:
            for i in range(len(run) - 1):
                cjk_tokens.append(run[i : i + 2])
            if len(run) <= 6:
                cjk_tokens.append(run)
    return en_tokens + cjk_tokens


def _build_corpus_idf() -> dict[str, float]:
    n_docs = len(CAD_PATTERN_CATALOG)
    df: dict[str, int] = {}
    for entry in CAD_PATTERN_CATALOG:
        doc_text = " ".join((entry.name, entry.title, " ".join(entry.feature_tags), " ".join(entry.keywords)))
        for tok in set(_tokenize_bilingual(doc_text)):
            df[tok] = df.get(tok, 0) + 1
    return {tok: math.log((n_docs - freq + 0.5) / (freq + 0.5) + 1.0) for tok, freq in df.items()}


_CORPUS_IDF: dict[str, float] = _build_corpus_idf()


def retrieve_cad_patterns(
    plan: ObjectPlan,
    *,
    primitives_dir: Path,
    top_k: int = 2,
    extra_query: str = "",
    vision_geom: Optional[Any] = None,
) -> list[tuple[CADPatternEntry, str]]:
    """
    Hybrid BM25 + Paradigm + Geometric-Cue retrieval of top-k mutually compatible CAD patterns.
    """
    query_blob = " ".join(
        [
            plan.object_name,
            plan.object_summary,
            plan.modeling_paradigm,
            " ".join(plan.recommended_primitives),
            " ".join(f"{p.name} {p.role} {p.primitive_type} {p.spatial_relation}" for p in plan.parts),
            " ".join(plan.ssr_plan),
            extra_query,
        ]
    ).lower()
    q_tokens = set(_tokenize_bilingual(query_blob))

    # Extract optional objective geometric cues from VisionGeometry2D
    vg_holes = len(getattr(vision_geom, "holes", []) or []) if (vision_geom and getattr(vision_geom, "ok", False)) else 0
    vg_aspect = float(getattr(vision_geom, "aspect_ratio_lw", 1.0)) if (vision_geom and getattr(vision_geom, "ok", False)) else 1.0

    scored: list[tuple[float, CADPatternEntry]] = []
    for entry in CAD_PATTERN_CATALOG:
        score = 0.0

        # 1. Paradigm match & explicit planner recommendation
        if plan.modeling_paradigm in entry.paradigms:
            score += 5.5
        if entry.name in plan.recommended_primitives:
            score += 4.2

        # 2. Exact phrase keyword hits (weighted by phrase specificity)
        for kw in entry.keywords:
            if kw in query_blob:
                score += 1.6 if len(kw) >= 3 else 1.1

        # 3. BM25-style IDF token overlap across bilingual title + tags + keywords
        doc_tokens = _tokenize_bilingual(
            " ".join((entry.name, entry.title, " ".join(entry.feature_tags), " ".join(entry.keywords)))
        )
        doc_tf: dict[str, int] = {}
        for t in doc_tokens:
            doc_tf[t] = doc_tf.get(t, 0) + 1
        doc_len = max(len(doc_tokens), 1)
        bm25 = 0.0
        k1, b, avgdl = 1.2, 0.75, 48.0
        for qt in q_tokens:
            tf = doc_tf.get(qt, 0)
            if tf > 0:
                idf = _CORPUS_IDF.get(qt, 0.5)
                bm25 += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * (doc_len / avgdl)))
        score += 0.9 * bm25

        # 4. Objective geometric cues
        if entry.prefers_through_holes and (plan.expected_through_holes >= 1 or vg_holes >= 1):
            score += 1.2
        if entry.prefers_high_aspect and vg_aspect >= 1.8:
            score += 0.8

        if score > 0.0:
            scored.append((score, entry))

    scored.sort(key=lambda item: item[0], reverse=True)
    if not scored:
        fallback = CATALOG_BY_NAME["extrude_shell"]
        scored = [(1.0, fallback)]

    chosen: list[tuple[CADPatternEntry, str]] = []
    blocked: set[str] = set()
    for _, entry in scored:
        if entry.name in blocked:
            continue
        p = primitives_dir / f"{entry.name}.py"
        if not p.exists():
            continue
        chosen.append((entry, p.read_text(encoding="utf-8").strip()))
        blocked.update(entry.anti_patterns)
        if len(chosen) >= top_k:
            break

    return chosen
