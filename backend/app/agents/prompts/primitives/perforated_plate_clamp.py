"""通用原语参考：精密多孔安装法兰板/定位板（中心大通孔 + 内外双组沉头/贯穿孔阵列 + 外缘安全倒角）。"""

import cadquery as cq

PARAMS = {
    "plate_width": 96.0,         # 安装板总宽 X (mm)
    "plate_height": 58.0,        # 安装板总高 Y (mm)
    "thickness": 10.0,           # 板材厚度 Z (mm)
    "corner_radius": 2.0,        # 四角小圆角 (mm)
    "center_bore_dia": 34.0,     # 中央大通孔直径 (mm)
    "inner_hole_dia": 7.5,       # 内侧四孔贯穿孔径 (mm)
    "inner_cbore_dia": 12.5,     # 内侧四孔沉头直径 (mm)
    "inner_cbore_depth": 4.5,    # 内侧沉头深度 (mm)
    "inner_pitch_x": 40.0,       # 内侧四孔横向孔距 (mm)
    "inner_pitch_y": 38.0,       # 内侧四孔纵向孔距 (mm)
    "outer_hole_dia": 7.5,       # 外侧四角通孔直径 (mm)
    "outer_pitch_x": 76.0,       # 外侧四角横向孔距 (mm)
    "outer_pitch_y": 38.0,       # 外侧四角纵向孔距 (mm)
}

W = PARAMS["plate_width"]
H = PARAMS["plate_height"]
T = PARAMS["thickness"]
CR = min(PARAMS["corner_radius"], min(W, H) * 0.15)

# Step 1: 构建精密矩形安装板主体
plate = cq.Workplane("XY").rect(W, H).extrude(T)
if CR >= 0.4:
    try:
        plate = plate.edges("|Z").fillet(CR)
    except Exception:
        pass

# Step 2: 一次性切穿中心大通孔与全部 8 处安装通孔（切刀由 Z=-2 延伸至 T+2 杜绝共面残留）
center_cut = (
    cq.Workplane("XY")
    .workplane(offset=-2.0)
    .circle(min(PARAMS["center_bore_dia"] / 2.0, min(W, H) * 0.42))
    .extrude(T + 4.0)
)
plate = plate.cut(center_cut)

# 内侧四孔 + 顶面沉头台阶
ix = PARAMS["inner_pitch_x"] / 2.0
iy = PARAMS["inner_pitch_y"] / 2.0
cb_d = min(PARAMS["inner_cbore_depth"], T * 0.65)
for sx in (-1.0, 1.0):
    for sy in (-1.0, 1.0):
        thru = (
            cq.Workplane("XY")
            .workplane(offset=-2.0)
            .center(sx * ix, sy * iy)
            .circle(PARAMS["inner_hole_dia"] / 2.0)
            .extrude(T + 4.0)
        )
        cbore = (
            cq.Workplane("XY")
            .workplane(offset=T - cb_d)
            .center(sx * ix, sy * iy)
            .circle(PARAMS["inner_cbore_dia"] / 2.0)
            .extrude(cb_d + 2.0)
        )
        plate = plate.cut(thru).cut(cbore)

# 外侧四角通孔
ox = min(PARAMS["outer_pitch_x"] / 2.0, W * 0.5 - PARAMS["outer_hole_dia"] * 0.9)
oy = min(PARAMS["outer_pitch_y"] / 2.0, H * 0.5 - PARAMS["outer_hole_dia"] * 0.9)
for sx in (-1.0, 1.0):
    for sy in (-1.0, 1.0):
        outer_cut = (
            cq.Workplane("XY")
            .workplane(offset=-2.0)
            .center(sx * ox, sy * oy)
            .circle(PARAMS["outer_hole_dia"] / 2.0)
            .extrude(T + 4.0)
        )
        plate = plate.cut(outer_cut)

bb = plate.val().BoundingBox()
result = plate.translate((
    -(bb.xmin + bb.xmax) / 2.0,
    -(bb.ymin + bb.ymax) / 2.0,
    -bb.zmin,
))
