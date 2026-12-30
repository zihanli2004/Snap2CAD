"""通用原语参考：多级阶梯圆柱主体/泵体/传感器/法兰轴（多段同轴圆柱 + 六角螺母/安装法兰 + 键槽外伸轴 + 侧向接口与安装底脚）。"""

import math
import cadquery as cq

PARAMS = {
    "main_diameter": 76.0,        # 主缸体/壳体直径 (mm)
    "main_length": 72.0,          # 主壳体轴向长度 Y (mm)
    "front_collar_dia": 46.0,     # 前端阶梯定位止口直径 (mm)
    "front_collar_len": 16.0,     # 前端定位止口长度 (mm)
    "shaft_dia": 18.0,            # 外伸传动轴/探头直径 (mm)
    "shaft_len": 38.0,            # 外伸轴长度 (mm)
    "keyway_width": 5.0,          # 轴端平键槽宽度 (mm)
    "keyway_depth": 2.5,          # 轴端平键槽深度 (mm)
    "foot_width": 86.0,           # 底部安装耳座总宽 X (mm)
    "foot_depth": 44.0,           # 底部安装耳座长度 Y (mm)
    "foot_thickness": 10.0,       # 底部安装底脚厚度 (mm)
    "foot_hole_dia": 9.0,         # 底脚安装通孔直径 (mm)
    "side_port_dia": 24.0,        # 侧面径向接口凸台外径 (mm)
    "side_port_bore": 13.0,       # 侧面接口内孔直径 (mm)
    "bolt_circle_dia": 62.0,      # 端面螺栓分度圆直径 (mm)
    "bolt_hole_dia": 6.5,         # 端面螺栓孔直径 (mm)
}

R_MAIN = PARAMS["main_diameter"] / 2.0
L_MAIN = PARAMS["main_length"]
R_COL = min(PARAMS["front_collar_dia"] / 2.0, R_MAIN * 0.85)
L_COL = PARAMS["front_collar_len"]
R_SHAFT = min(PARAMS["shaft_dia"] / 2.0, R_COL * 0.75)
L_SHAFT = PARAMS["shaft_len"]
FOOT_T = PARAMS["foot_thickness"]
Z_AXIS = R_MAIN + FOOT_T * 0.55

# Step 1: 沿 -Y/+Y 轴向（以 XZ 平面为截面）构建多级同轴圆柱主体 + 前端定位止口 + 键槽外伸轴
# 注意 Workplane("XZ") 法向为 -Y，正向拉伸沿 -Y（朝向正前方）
main_body = (
    cq.Workplane("XZ")
    .workplane(offset=-L_MAIN / 2.0)
    .center(0.0, Z_AXIS)
    .circle(R_MAIN)
    .extrude(L_MAIN)
)

# 前端凸缘盖板与阶梯止口（沿 -Y 向前伸出，重叠嵌入 2mm）
front_collar = (
    cq.Workplane("XZ")
    .workplane(offset=L_MAIN / 2.0 - 2.0)
    .center(0.0, Z_AXIS)
    .circle(R_COL)
    .extrude(L_COL + 2.0)
)

# 轴端外伸传动轴（重叠嵌入 3mm）
shaft = (
    cq.Workplane("XZ")
    .workplane(offset=L_MAIN / 2.0 + L_COL - 3.0)
    .center(0.0, Z_AXIS)
    .circle(R_SHAFT)
    .extrude(L_SHAFT + 3.0)
)

# Step 2: 底部安装底座（Z ∈ [0, FOOT_T]）与垂直支撑颈部连接圆柱主体
foot_plate = (
    cq.Workplane("XY")
    .rect(PARAMS["foot_width"], PARAMS["foot_depth"])
    .extrude(FOOT_T)
)
neck = (
    cq.Workplane("XY")
    .workplane(offset=FOOT_T - 2.0)
    .rect(R_MAIN * 1.15, PARAMS["foot_depth"] * 0.88)
    .extrude(Z_AXIS - FOOT_T + 4.0)
)

# Step 3: 左侧 (-X) 径向圆柱接口凸台（沿 X 方向与主体重叠嵌入）
r_port = PARAMS["side_port_dia"] / 2.0
side_boss = (
    cq.Workplane("YZ")
    .workplane(offset=-(R_MAIN + 8.0))
    .center(0.0, Z_AXIS)
    .circle(r_port)
    .extrude(R_MAIN * 0.65 + 8.0)
)

body = main_body.union(front_collar).union(shaft).union(foot_plate).union(neck).union(side_boss)

# Step 4: 全部贯穿/盲孔特征（放在合并之后切出，杜绝填死）
# 4a. 轴端顶部键槽
kw = min(PARAMS["keyway_width"], R_SHAFT * 0.9)
kd = min(PARAMS["keyway_depth"], R_SHAFT * 0.45)
keyway_cut = (
    cq.Workplane("XZ")
    .workplane(offset=L_MAIN / 2.0 + L_COL + 3.0)
    .center(0.0, Z_AXIS + R_SHAFT - kd / 2.0 + 1.0)
    .rect(kw, kd + 2.0)
    .extrude(L_SHAFT)
)
body = body.cut(keyway_cut)

# 4b. 侧面接口中心内孔
side_bore = (
    cq.Workplane("YZ")
    .workplane(offset=-(R_MAIN + 12.0))
    .center(0.0, Z_AXIS)
    .circle(min(PARAMS["side_port_bore"] / 2.0, r_port * 0.72))
    .extrude(28.0)
)
body = body.cut(side_bore)

# 4c. 端面 4 处圆周阵列螺栓安装孔
r_bc = min(PARAMS["bolt_circle_dia"] / 2.0, R_MAIN - PARAMS["bolt_hole_dia"] - 2.0)
if r_bc > R_COL + PARAMS["bolt_hole_dia"] * 0.6:
    for deg in (45.0, 135.0, 225.0, 315.0):
        rad = math.radians(deg)
        bx = r_bc * math.cos(rad)
        bz = Z_AXIS + r_bc * math.sin(rad)
        bcut = (
            cq.Workplane("XZ")
            .workplane(offset=L_MAIN / 2.0 - 12.0)
            .center(bx, bz)
            .circle(PARAMS["bolt_hole_dia"] / 2.0)
            .extrude(16.0)
        )
        body = body.cut(bcut)

# 4d. 底脚左右对称安装通孔（完全贯穿底板）
fx = max(R_MAIN * 0.72, PARAMS["foot_width"] * 0.5 - PARAMS["foot_hole_dia"] * 1.1)
for sx in (-1.0, 1.0):
    fcut = (
        cq.Workplane("XY")
        .workplane(offset=-2.0)
        .center(sx * fx, 0.0)
        .circle(PARAMS["foot_hole_dia"] / 2.0)
        .extrude(FOOT_T + 6.0)
    )
    body = body.cut(fcut)

bb = body.val().BoundingBox()
result = body.translate((
    -(bb.xmin + bb.xmax) / 2.0,
    -(bb.ymin + bb.ymax) / 2.0,
    -bb.zmin,
))
