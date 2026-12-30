"""通用原语参考：回转母线建模（Revolve）、中空容器壁厚与阶梯防滑环。"""

import cadquery as cq

PARAMS = {
    "bottom_diameter": 64.0,  # 底部外径 (mm)
    "top_diameter": 80.0,     # 杯口外径 (mm)
    "height": 160.0,          # 总高度 (mm)
    "wall_thickness": 3.5,    # 杯壁厚度 (mm)
    "bottom_thickness": 6.0,  # 杯底厚度 (mm)
    "collar_height": 22.0,    # 顶部阶梯环高度 (mm)
    "collar_step": 1.6,       # 阶梯防滑环外扩量 (mm)
    "rim_fillet": 1.0,        # 杯口安全圆角 (mm)
}

R_BOT = PARAMS["bottom_diameter"] / 2.0
R_TOP = PARAMS["top_diameter"] / 2.0
H = PARAMS["height"]
T = PARAMS["wall_thickness"]
T_BOT = PARAMS["bottom_thickness"]
COL_H = min(PARAMS["collar_height"], H * 0.35)
COL_STEP = PARAMS["collar_step"]

# Step 1 (Sketch -> Revolve): 在 XZ 平面绘制中空容器右侧闭合母线轮廓并绕 Z 轴回转 360°
# 注意所有点的 X 坐标必须 >= 0，避免回转自交
r_collar_base = R_BOT + (R_TOP - R_BOT) * ((H - COL_H) / H)
r_inner_top = max(R_TOP - T, 4.0)
r_inner_bot = max(R_BOT - T, 4.0)

profile_pts = [
    (0.0, 0.0),
    (R_BOT, 0.0),
    (r_collar_base, H - COL_H),
    (r_collar_base + COL_STEP, H - COL_H + 1.5),
    (R_TOP + COL_STEP, H),
    (r_inner_top, H),
    (r_inner_bot, T_BOT),
    (0.0, T_BOT),
]

cup = (
    cq.Workplane("XZ")
    .polyline(profile_pts)
    .close()
    .revolve(360.0, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0))
)

# Step 2 (Refinement): 对顶口与底缘应用安全圆角
safe_r = min(PARAMS["rim_fillet"], T * 0.28)
if safe_r >= 0.25:
    try:
        cup = cup.edges(">Z").fillet(safe_r)
    except Exception:
        pass
    try:
        cup = cup.edges("<Z").fillet(min(safe_r * 1.5, T_BOT * 0.3))
    except Exception:
        pass

# 对齐底面至 Z = 0
bb = cup.val().BoundingBox()
result = cup.translate((
    -(bb.xmin + bb.xmax) / 2.0,
    -(bb.ymin + bb.ymax) / 2.0,
    -bb.zmin,
))
