"""通用原语参考：沿 +Z 水平封闭卵形切片放样流线外壳（Loft，前后端 100% 圆润无平切面、底面自然贴地 Z=0）+ 贴面滚轮/中键。"""

import math
import cadquery as cq

PARAMS = {
    "length": 110.0,          # 壳体总长 (mm)
    "width": 64.0,            # 壳体最大宽度 (mm)
    "height": 38.0,           # 壳体拱背最高点 (mm)
    "wheel_radius": 8.0,      # 滚轮半径 (mm)
    "wheel_width": 6.0,       # 滚轮厚度 (mm)
    "slot_length": 20.0,      # 滚轮槽长度 (mm)
    "slot_width": 8.5,        # 滚轮槽宽度 (mm)
    "dpi_length": 11.0,       # 中键/DPI 键长度 (mm)
    "dpi_width": 5.2,         # 中键/DPI 键宽度 (mm)
    "base_fillet": 1.2,       # 底缘安全圆角 (mm)
}

L = PARAMS["length"]
W = PARAMS["width"]
H = PARAMS["height"]

# 水平 XY 切片参数（沿 +Z 从底面 Z=0 堆叠放样至顶峰 Z=H）：
# 相比沿 X 放样垂直截面，水平切片法能保证俯视图前后两端 100% 圆润闭合无竖直平切面，且底面天然平整贴地 Z=0、绝不需要假底板！
# 每层定义为 (z_frac, x_rear_frac, x_front_frac, half_w_frac)
Z_SLICES = [
    (0.00, -0.50,  0.50, 0.50),
    (0.24, -0.49,  0.46, 0.49),
    (0.52, -0.45,  0.37, 0.43),
    (0.76, -0.37,  0.22, 0.32),
    (0.93, -0.26,  0.04, 0.17),
    (1.00, -0.17, -0.07, 0.05),
]


def _oval_xy_pts(x_min: float, x_max: float, half_w: float, n_pts: int = 24) -> list[tuple[float, float]]:
    """在 XY 平面生成前后端完全圆润、后宽前收的闭合卵形点列（配合 periodic=True 周期样条）。"""
    xc = 0.5 * (x_min + x_max)
    rx = max(2.0, 0.5 * (x_max - x_min))
    pts: list[tuple[float, float]] = []
    for i in range(n_pts):
        ang = 2.0 * math.pi * i / float(n_pts)
        ca = math.cos(ang)
        sa = math.sin(ang)
        # 前端 (ca > 0) 略微收窄、尾端 (ca < 0) 饱满圆润
        egg = 1.0 - 0.08 * ca
        x = xc + rx * ca
        y = half_w * sa * egg
        pts.append((x, y))
    return pts


def _crown_z_at_x(x_pos: float) -> float:
    """根据 Z_SLICES 前端边界插值计算中轴线 (y=0) 在 x_pos 处的顶面高度，用于精确贴面嵌入滚轮与按键。"""
    pts = [(xf * L, zf * H) for zf, _, xf, _ in Z_SLICES]
    if x_pos >= pts[0][0]:
        return 0.0
    for i in range(len(pts) - 1):
        x0, z0 = pts[i]
        x1, z1 = pts[i + 1]
        if x1 <= x_pos <= x0:
            t = (x0 - x_pos) / max(1e-6, x0 - x1)
            return z0 + t * (z1 - z0)
    return H


def _surface_z_at(shape: cq.Workplane, x: float, y: float) -> float:
    """用 OCCT 竖直细圆柱求交精确查询曲面上 (x, y) 处的真实顶面 Z 坐标，彻底杜绝滚轮/中键悬空或沉没！"""
    bb = shape.val().BoundingBox()
    probe = (
        cq.Workplane("XY")
        .workplane(offset=bb.zmin - 2.0)
        .center(x, y)
        .circle(0.35)
        .extrude(bb.zlen + 4.0)
    )
    inter = shape.intersect(probe)
    return inter.val().BoundingBox().zmax if inter.vals() else bb.zmax


# Step 1 (Sketch -> Loft along +Z): 沿 +Z 堆叠 6 层闭合周期样条卵形切片并平滑放样（长轴沿 X：尾 -X、前端 +X！）
# 注意顶层 Z=1.0 必须收敛至极小椭圆 (half_w_frac <= 0.05)，严禁留大平顶变成方头面包块！
wp = cq.Workplane("XY")
prev_z = 0.0
for idx, (zf, xr, xf, wf) in enumerate(Z_SLICES):
    z_cur = zf * H
    if idx > 0:
        wp = wp.workplane(offset=z_cur - prev_z)
    pts = _oval_xy_pts(xr * L, xf * L, wf * W, n_pts=24)
    wp = wp.spline(pts, periodic=True).close()
    prev_z = z_cur

shell_body = wp.loft(ruled=False)

# Step 2 (Refinement): 用精确 OCCT 曲面查询 _surface_z_at() 定位滚轮与中键，保证露出比例 100% 精准！
wheel_x = 0.25 * L
z_roof_wheel = _surface_z_at(shell_body, wheel_x, 0.0)
wheel_r = PARAMS["wheel_radius"]
wheel_cz = z_roof_wheel - wheel_r * 0.55  # 精确露出 45% 直径于顶面曲面之上

slot_cutter = (
    cq.Workplane("XY")
    .slot2D(PARAMS["slot_length"], PARAMS["slot_width"])
    .extrude(wheel_r * 2.2)
    .translate((wheel_x, 0.0, wheel_cz - wheel_r * 0.5))
)
shell_body = shell_body.cut(slot_cutter)

# 滚轮轴线沿 Y 轴（XZ 平面画圆双向拉伸），wheel_width 应窄于直径；
# 滚轮底部已深嵌槽底 4mm 实现单实体连通，隐藏内轴下移至槽内避免穿出顶部曲面形成十字凸起
wheel = (
    cq.Workplane("XZ")
    .circle(wheel_r)
    .extrude(PARAMS["wheel_width"] / 2.0, both=True)
    .translate((wheel_x, 0.0, wheel_cz))
)
axle = (
    cq.Workplane("XZ")
    .circle(min(wheel_r * 0.3, 2.2))
    .extrude(PARAMS["slot_width"] / 2.0 + 1.5, both=True)
    .translate((wheel_x, 0.0, wheel_cz - wheel_r * 0.35))
)

# 滚轮正后方的长圆滑嵌入式 DPI 中键（精确查询该点真实曲面高度，向下深嵌 4.5mm、顶面清晰露出 1.2mm）
dpi_x = 0.06 * L
z_roof_dpi = _surface_z_at(shell_body, dpi_x, 0.0)
dpi_btn = (
    cq.Workplane("XY")
    .slot2D(PARAMS["dpi_length"], PARAMS["dpi_width"])
    .extrude(5.7)
    .translate((dpi_x, 0.0, z_roof_dpi - 4.5))
)

body = shell_body.union(wheel).union(axle).union(dpi_btn)

# Step 3: 底缘安全圆角
if PARAMS["base_fillet"] >= 0.3:
    try:
        body = body.edges("<Z").fillet(min(PARAMS["base_fillet"], 1.0))
    except Exception:
        pass

bb = body.val().BoundingBox()
result = body.translate((
    -(bb.xmin + bb.xmax) / 2.0,
    -(bb.ymin + bb.ymax) / 2.0,
    -bb.zmin,
))
