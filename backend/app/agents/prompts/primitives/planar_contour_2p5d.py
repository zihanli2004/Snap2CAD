"""通用原语参考：2.5D 扁平对称轮廓拉伸件 + 贯通异形功能口/圆孔 + 阶梯嵌片（先合主体再统一切穿全部通孔，绝不填死孔洞）。"""

import math
import cadquery as cq

PARAMS = {
    "total_length": 120.0,       # 器物总长 (mm)
    "head_max_width": 60.0,      # 头部最大宽度 (mm)
    "handle_min_width": 30.0,    # 手柄最窄处宽度 (mm)
    "thickness": 5.0,            # 整体板厚 (mm)
    "inlay_step_depth": 0.6,     # 头部嵌片双面浅台阶深度 (mm)
    "opener_hole_width": 28.0,   # 头部功能通孔宽度 (mm)
    "opener_hole_height": 18.0,  # 头部功能通孔高度 (mm)
    "opener_hole_y": 32.0,       # 头部功能通孔中心 Y 坐标 (mm)
    "tooth_bump_height": 2.5,    # 开瓶卡齿微凸高度 (mm)
    "tail_hole_dia": 9.0,        # 尾部圆通孔直径 (mm)
    "tail_hole_y": -44.0,        # 尾部圆通孔中心 Y 坐标 (mm)
    "edge_fillet": 1.2,          # 外周安全圆角 (mm)
}

L = PARAMS["total_length"]
T = PARAMS["thickness"]


def _build_symmetric_closed_pts(half_profile: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """
    由对称半宽轮廓 [(half_w, y), ...]（从尾部 y_min 到头部 y_max）自动生成无重复点的闭合左右对称点列。
    注意：配合 .spline(pts, periodic=True).close() 时严禁把起点重复写在末尾，防止 BSplCLib::Interpolate 报错！
    """
    y_bot = half_profile[0][1] - 2.5
    y_top = half_profile[-1][1] + 4.0
    hw_bot = half_profile[0][0] * 0.65
    right_side = [(hw, y) for hw, y in half_profile]
    left_side = [(-hw, y) for hw, y in reversed(half_profile)]
    pts: list[tuple[float, float]] = [(0.0, y_bot), (hw_bot, y_bot)] + right_side + [(0.0, y_top)] + left_side + [(-hw_bot, y_bot)]
    # 去重过滤相邻间距过近的点
    cleaned: list[tuple[float, float]] = []
    for p in pts:
        if not cleaned or math.hypot(p[0] - cleaned[-1][0], p[1] - cleaned[-1][1]) >= 0.8:
            cleaned.append(p)
    if len(cleaned) >= 2 and math.hypot(cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]) < 0.8:
        cleaned.pop()
    return cleaned


# Step 1 (Sketch -> Extrude): 使用实测或参数化的对称半宽轮廓构造平滑闭合 2.5D 主体（严格左右对称，绝不画歪！）
hw_head = PARAMS["head_max_width"] / 2.0
hw_neck = PARAMS["handle_min_width"] / 2.0
half_profile = [
    (hw_neck * 0.92, -0.46 * L),
    (hw_neck * 1.00, -0.35 * L),
    (hw_neck * 0.98, -0.20 * L),
    (hw_neck * 1.12, -0.05 * L),
    (hw_head * 0.84,  0.10 * L),
    (hw_head * 1.00,  0.25 * L),
    (hw_head * 0.94,  0.38 * L),
    (hw_head * 0.62,  0.46 * L),
]
outer_pts = _build_symmetric_closed_pts(half_profile)

body = (
    cq.Workplane("XY")
    .spline(outer_pts, periodic=True)
    .close()
    .extrude(T)
)

# Step 2 (Refinement - Shallow Inlay Step): 若存在内嵌金属片，只切双面浅台阶（绝不在切孔后再用实心体 union 覆盖！）
step_d = min(PARAMS["inlay_step_depth"], T * 0.2)
if step_d >= 0.2:
    inlay_r_x = hw_head * 0.78
    inlay_r_y = 0.21 * L
    inlay_cy = 0.26 * L
    top_recess = (
        cq.Workplane("XY")
        .workplane(offset=T - step_d)
        .center(0.0, inlay_cy)
        .ellipse(inlay_r_x, inlay_r_y)
        .extrude(step_d + 1.0)
    )
    bot_recess = (
        cq.Workplane("XY")
        .workplane(offset=-1.0)
        .center(0.0, inlay_cy)
        .ellipse(inlay_r_x, inlay_r_y)
        .extrude(step_d + 1.0)
    )
    body = body.cut(top_recess).cut(bot_recess)

# Step 3 (Through-Holes LAST!): 在最终合体实体上一次性上下完全贯穿切除全部通孔（切刀长度 T + 4mm 防止共面残留）
ow = PARAMS["opener_hole_width"] / 2.0
oh = PARAMS["opener_hole_height"] / 2.0
oy = PARAMS["opener_hole_y"]
tb = PARAMS["tooth_bump_height"]

# 带底部微凸卡齿的圆润 D 形开瓶通孔（严格关于 X=0 对称，且不重复首尾点）
opener_cut_pts = [
    (0.0, oy - oh + tb),
    (ow * 0.38, oy - oh),
    (ow * 0.88, oy - oh * 0.55),
    (ow * 1.00, oy + oh * 0.20),
    (ow * 0.82, oy + oh * 0.90),
    (0.0, oy + oh * 1.00),
    (-ow * 0.82, oy + oh * 0.90),
    (-ow * 1.00, oy + oh * 0.20),
    (-ow * 0.88, oy - oh * 0.55),
    (-ow * 0.38, oy - oh),
]
opener_cutter = (
    cq.Workplane("XY")
    .workplane(offset=-2.0)
    .spline(opener_cut_pts, periodic=True)
    .close()
    .extrude(T + 4.0)
)

tail_cutter = (
    cq.Workplane("XY")
    .workplane(offset=-2.0)
    .center(0.0, PARAMS["tail_hole_y"])
    .circle(PARAMS["tail_hole_dia"] / 2.0)
    .extrude(T + 4.0)
)

body = body.cut(opener_cutter).cut(tail_cutter)

# Step 4: 仅对顶底外沿施加安全圆角
safe_r = min(PARAMS["edge_fillet"], (T - 2.0 * step_d) * 0.35)
if safe_r >= 0.3:
    try:
        body = body.edges(">Z or <Z").fillet(safe_r)
    except Exception:
        pass

bb = body.val().BoundingBox()
result = body.translate((
    -(bb.xmin + bb.xmax) / 2.0,
    -(bb.ymin + bb.ymax) / 2.0,
    -bb.zmin,
))
