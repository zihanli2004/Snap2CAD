"""通用原语参考：多级机加工壳体/仪表外壳（阶梯底座 + 顶部接口凸台 + 侧向螺纹口/沉头安装孔 + 凹陷面板）。"""

import math
import cadquery as cq

PARAMS = {
    "body_width": 62.0,          # 主壳体宽度 X (mm)
    "body_depth": 44.0,          # 主壳体深度 Y (mm)
    "body_height": 88.0,         # 上壳体高度 Z (mm)
    "base_height": 28.0,         # 下阶梯金属基座高度 Z (mm)
    "base_step_inset": 1.5,      # 基座相对主壳体微缩台阶 (mm)
    "corner_fillet": 2.5,        # 竖直外棱圆角 (mm)
    "panel_width": 44.0,         # 正面凹陷视窗/面板宽度 (mm)
    "panel_height": 42.0,        # 正面凹陷视窗/面板高度 (mm)
    "panel_depth": 2.0,          # 面板凹陷深度 (mm)
    "top_boss_dia": 22.0,        # 顶部圆柱连接器/传感器外径 (mm)
    "top_boss_height": 18.0,     # 顶部连接器凸起高度 (mm)
    "top_boss_offset_x": 12.0,   # 顶部连接器 X 偏置 (mm)
    "side_port_dia": 14.0,       # 底部基座侧面通道孔径 (mm)
    "side_port_depth": 22.0,     # 侧面孔深 (mm)
    "bolt_hole_dia": 4.2,        # 侧面/顶面安装螺钉孔径 (mm)
}

W = PARAMS["body_width"]
D = PARAMS["body_depth"]
H_BODY = PARAMS["body_height"]
H_BASE = PARAMS["base_height"]
INSET = PARAMS["base_step_inset"]
CR = min(PARAMS["corner_fillet"], min(W, D) * 0.2)

# Step 1: 下部机加工阶梯基座（底面位于 Z=0）
base_w = max(W - 2.0 * INSET, 10.0)
base_d = max(D - 2.0 * INSET, 10.0)
base_block = (
    cq.Workplane("XY")
    .rect(base_w, base_d)
    .extrude(H_BASE + 2.0)  # 向上嵌入主壳体 2mm 保证单连通
)

# Step 2: 上部主仪器/外设壳体（Z ∈ [H_BASE, H_BASE + H_BODY]）
upper_housing = (
    cq.Workplane("XY")
    .workplane(offset=H_BASE)
    .rect(W, D)
    .extrude(H_BODY)
)
try:
    upper_housing = upper_housing.edges("|Z").fillet(CR)
except Exception:
    pass

body = base_block.union(upper_housing)

# Step 3: 顶部阶梯连接器/法兰凸台（下嵌入 2mm）
r_boss = PARAMS["top_boss_dia"] / 2.0
bx = max(-(W * 0.5 - r_boss - 3.0), min(W * 0.5 - r_boss - 3.0, PARAMS["top_boss_offset_x"]))
top_boss = (
    cq.Workplane("XY")
    .workplane(offset=H_BASE + H_BODY - 2.0)
    .center(bx, 0.0)
    .circle(r_boss)
    .extrude(PARAMS["top_boss_height"] * 0.55 + 2.0)
)
top_boss_neck = (
    cq.Workplane("XY")
    .workplane(offset=H_BASE + H_BODY + PARAMS["top_boss_height"] * 0.55 - 1.0)
    .center(bx, 0.0)
    .circle(r_boss * 0.78)
    .extrude(PARAMS["top_boss_height"] * 0.45 + 1.0)
)
body = body.union(top_boss).union(top_boss_neck)

# Step 4: 正面 (-Y) 凹陷视窗/按键面板与两侧基座贯穿通道孔
panel_z = H_BASE + H_BODY * 0.56
panel_cut = (
    cq.Workplane("XZ")
    .workplane(offset=D / 2.0 - PARAMS["panel_depth"])
    .center(0.0, panel_z)
    .rect(min(PARAMS["panel_width"], W - 8.0), min(PARAMS["panel_height"], H_BODY - 16.0))
    .extrude(PARAMS["panel_depth"] + 4.0)
)
body = body.cut(panel_cut)

# 基座左右 (+X / -X) 同轴流体/线缆接口盲孔
port_r = min(PARAMS["side_port_dia"] / 2.0, H_BASE * 0.36, base_d * 0.36)
port_z = H_BASE * 0.5
port_right = (
    cq.Workplane("YZ")
    .workplane(offset=base_w / 2.0 - PARAMS["side_port_depth"])
    .center(0.0, port_z)
    .circle(port_r)
    .extrude(PARAMS["side_port_depth"] + 4.0)
)
port_left = (
    cq.Workplane("YZ")
    .workplane(offset=-base_w / 2.0 - 4.0)
    .center(0.0, port_z)
    .circle(port_r)
    .extrude(PARAMS["side_port_depth"] + 4.0)
)
body = body.cut(port_right).cut(port_left)

# 顶部四角沉头螺钉孔
bh_r = PARAMS["bolt_hole_dia"] / 2.0
hx = W * 0.5 - max(5.0, CR + bh_r + 1.5)
hy = D * 0.5 - max(5.0, CR + bh_r + 1.5)
for sx in (-1.0, 1.0):
    for sy in (-1.0, 1.0):
        px, py = sx * hx, sy * hy
        if math.hypot(px - bx, py) > r_boss + bh_r + 1.5:
            bolt_cut = (
                cq.Workplane("XY")
                .workplane(offset=H_BASE + H_BODY - 6.0)
                .center(px, py)
                .circle(bh_r)
                .extrude(8.0)
            )
            body = body.cut(bolt_cut)

bb = body.val().BoundingBox()
result = body.translate((
    -(bb.xmin + bb.xmax) / 2.0,
    -(bb.ymin + bb.ymax) / 2.0,
    -bb.zmin,
))
