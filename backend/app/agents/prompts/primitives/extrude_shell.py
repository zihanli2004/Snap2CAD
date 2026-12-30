"""通用原语参考：截面草图拉伸、折弯支架、抽壳与布尔开槽。"""

import math
import cadquery as cq

PARAMS = {
    "width": 75.0,          # 支架总宽 (mm)
    "base_depth": 84.0,     # 底座前后深 (mm)
    "back_height": 110.0,   # 背板竖直投影高度 (mm)
    "tilt_angle": 68.0,     # 背板倾斜角 (deg)
    "wall_thickness": 5.0,  # 主体壁厚 (mm)
    "lip_depth": 14.0,      # 前方承托托槽深度 (mm)
    "lip_height": 14.0,     # 前挡边高度 (mm)
    "slot_width": 20.0,     # 背板中央充电线槽宽 (mm)
    "slot_height": 34.0,    # 充电线槽高度 (mm)
    "base_cutout_w": 36.0,  # 底座减重镂空宽 (mm)
    "base_cutout_d": 40.0,  # 底座减重镂空深 (mm)
    "fillet_radius": 1.5,   # 外棱安全倒圆角 (mm)
}

W = PARAMS["width"]
D = PARAMS["base_depth"]
H = PARAMS["back_height"]
T = PARAMS["wall_thickness"]
LIP_D = PARAMS["lip_depth"]
LIP_H = PARAMS["lip_height"]
ANGLE_RAD = math.radians(PARAMS["tilt_angle"])

# Step 1 (Sketch -> Extrude): 在 YZ 侧面绘制折弯支架封闭截面轮廓并沿 X 双向对称拉伸
# 使底面严格贴合 Z = 0
back_dx = (H - T) / math.tan(ANGLE_RAD)
y_front = -D / 2.0
y_back = D / 2.0
y_bend = y_front + LIP_D + T
y_top = min(y_back - T, y_bend + back_dx)
y_rear_foot = y_back

# 外轮廓闭合折线：底座 + 后支腿 + 倾斜背板 + 前托槽与挡边
pts = [
    (y_front, 0.0),
    (y_rear_foot, 0.0),
    (y_rear_foot, T),
    (y_top + T, H * 0.52),
    (y_top, H),
    (y_top - T, H),
    (y_bend - T, T + 4.0),
    (y_front + T, T + 4.0),
    (y_front + T, T + 4.0 + LIP_H),
    (y_front, T + 4.0 + LIP_H),
    (y_front, 0.0),
]

# 简化为稳定可靠的单连通折弯截面：底板 + 倾斜背板 + 后斜撑 + 前挡边
# 使用分部布尔合并确保任意角度下无自相交
base_plate = (
    cq.Workplane("XY")
    .box(W, D, T, centered=(True, True, False))
)

# 倾斜背板主体
back_len = (H - T) / math.sin(ANGLE_RAD)
back_panel = (
    cq.Workplane("XY")
    .box(W, T, back_len, centered=(True, True, False))
    .rotate((0, 0, 0), (1, 0, 0), -(90.0 - PARAMS["tilt_angle"]))
    .translate((0.0, y_bend, T * 0.5))
)

# 后方支撑斜肋（左右双立板）
rib_t = max(T * 0.9, 3.0)
rib_z_top = H * 0.62
rib_y_top = y_bend + (rib_z_top - T * 0.5) / math.tan(ANGLE_RAD)
rib_profile = [
    (y_bend + T * 0.5, T * 0.5),
    (y_back - T * 0.5, T * 0.5),
    (rib_y_top, rib_z_top),
]
left_rib = (
    cq.Workplane("YZ")
    .polyline(rib_profile)
    .close()
    .extrude(rib_t)
    .translate((-W / 2.0, 0.0, 0.0))
)
right_rib = (
    cq.Workplane("YZ")
    .polyline(rib_profile)
    .close()
    .extrude(rib_t)
    .translate((W / 2.0 - rib_t, 0.0, 0.0))
)

# 前方水平承托槽与前挡边
cradle_y = y_bend - LIP_D / 2.0
cradle_z = T + 8.0
cradle_floor = (
    cq.Workplane("XY")
    .box(W, LIP_D + T, T, centered=(True, True, False))
    .translate((0.0, cradle_y, cradle_z))
)
front_lip = (
    cq.Workplane("XY")
    .box(W, T, LIP_H, centered=(True, True, False))
    .translate((0.0, y_bend - LIP_D - T / 2.0, cradle_z))
)
# 连接承托槽到底座的前支撑立板
front_post = (
    cq.Workplane("XY")
    .box(W, T, cradle_z + T * 0.5, centered=(True, True, False))
    .translate((0.0, y_bend, 0.0))
)

body = (
    base_plate
    .union(back_panel)
    .union(left_rib)
    .union(right_rib)
    .union(cradle_floor)
    .union(front_lip)
    .union(front_post)
)

# Step 2 (Refinement): 布尔切槽（拉伸深度超出被切面，避免共面退化）
slot_w = min(PARAMS["slot_width"], W - 2.0 * rib_t - 6.0)
slot_h = min(PARAMS["slot_height"], H * 0.5)
cable_slot = (
    cq.Workplane("XY")
    .box(slot_w, D * 1.4, slot_h, centered=(True, True, False))
    .translate((0.0, 0.0, cradle_z + T + 4.0))
)
body = body.cut(cable_slot)

# 底座减重开口
cut_w = min(PARAMS["base_cutout_w"], W - 2.0 * rib_t - 8.0)
cut_d = min(PARAMS["base_cutout_d"], D - 24.0)
if cut_w > 6.0 and cut_d > 6.0:
    base_cut = (
        cq.Workplane("XY")
        .box(cut_w, cut_d, T * 3.0, centered=(True, True, True))
        .translate((0.0, 6.0, T * 0.5))
    )
    body = body.cut(base_cut)

# Step 3: 选择性安全倒圆角（半径严格小于壁厚 1/3）
safe_r = min(PARAMS["fillet_radius"], T * 0.28)
if safe_r >= 0.3:
    try:
        body = body.edges("|X").fillet(safe_r)
    except Exception:
        pass

# 统一居中并对齐底面至 Z = 0
bb = body.val().BoundingBox()
result = body.translate((
    -(bb.xmin + bb.xmax) / 2.0,
    -(bb.ymin + bb.ymax) / 2.0,
    -bb.zmin,
))
