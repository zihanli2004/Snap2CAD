"""通用原语参考：圆环底座 + 饱满弧腹敞口回转碗身 + 铆钉座与切向扫掠下垂提手（Sweep + Mirror）。"""

import math
import cadquery as cq

PARAMS = {
    "rim_diameter": 260.0,     # 碗口外径 (mm)
    "base_diameter": 135.0,    # 底部圆环底座外径 (mm)
    "base_height": 22.0,       # 底部圆环底座高度 (mm)
    "bowl_height": 92.0,       # 弧腹碗身垂直高度 (mm)
    "wall_thickness": 3.0,     # 器皿壁厚 (mm)
    "bottom_thickness": 4.5,   # 锅底厚度 (mm)
    "boss_radius": 11.0,       # 提手铆钉凸台半径 (mm)
    "handle_wire_dia": 7.0,    # 提手圆杆直径 (mm)
    "handle_drop": 42.0,       # 提手弧环下垂深度 (mm)
    "handle_out_span": 26.0,   # 提手向外拱出距离 (mm)
    "rim_fillet": 0.8,         # 口沿安全圆角 (mm)
}

R_RIM = PARAMS["rim_diameter"] / 2.0
R_BASE = PARAMS["base_diameter"] / 2.0
H_BASE = PARAMS["base_height"]
H_BOWL = PARAMS["bowl_height"]
Z_RIM = H_BASE + H_BOWL
T = PARAMS["wall_thickness"]
T_BOT = PARAMS["bottom_thickness"]
WIRE_R = PARAMS["handle_wire_dia"] / 2.0


def _bowl_outer_r(t: float) -> float:
    """t in [0, 1]（0=底座顶, 1=锅沿）对应的饱满半球形弧腹外半径，严禁写成垂直直筒！"""
    t_c = max(0.0, min(1.0, t))
    return R_BASE + (R_RIM - R_BASE) * (math.sin(t_c * math.pi / 2.0) ** 0.78)


# Step 1 (Sketch -> Revolve): XZ 平面一次性绘制“圆环底座 + 弧腹外壁 + 折返内壁”单一闭合截面并绕全局 Z 轴回转
steps = 10
outer_pts: list[tuple[float, float]] = [
    (0.0, H_BASE - 4.0),          # 底座内底（留浅凹槽或平底）
    (R_BASE - T, H_BASE - 4.0),
    (R_BASE - T, 0.0),            # 底座圈内脚接地
    (R_BASE, 0.0),                # 底座圈外脚接地
    (R_BASE, H_BASE),             # 底座圈顶缘衔接碗底
]
for i in range(1, steps + 1):
    t = i / float(steps)
    outer_pts.append((_bowl_outer_r(t), H_BASE + H_BOWL * t))

# 折返沿碗内壁向下至碗底中心
inner_pts: list[tuple[float, float]] = []
for i in range(steps, 0, -1):
    t = i / float(steps)
    z = H_BASE + T_BOT + (H_BOWL - T_BOT) * t
    r_in = max(_bowl_outer_r(t) - T, 6.0)
    inner_pts.append((r_in, z))
inner_pts.append((max(R_BASE - T, 6.0), H_BASE + T_BOT))
inner_pts.append((0.0, H_BASE + T_BOT))

vessel = (
    cq.Workplane("XZ")
    .polyline(outer_pts + inner_pts)
    .close()
    .revolve(360.0, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0))
)

# Step 2 (Boss + Sweep + Mirror): 在弧腹中下部添加圆形铆钉座 + 沿碗壁外侧自然下垂的弧形提环
t_mount = 0.56
z_mount = H_BASE + H_BOWL * t_mount
r_mount = _bowl_outer_r(t_mount)

# 提环路径：位于碗壁外侧自然下垂的 U 形提环（两端通过双铆钉座稳固焊接于外壁，内端嵌入壁厚一半防穿出内壁）
y_half = 24.0
x_wall_at_boss = math.sqrt(max(10.0, r_mount ** 2 - y_half ** 2))
x_root = x_wall_at_boss + 2.5
z_low = max(H_BASE * 0.4, z_mount - PARAMS["handle_drop"])
x_low = _bowl_outer_r(max(0.05, (z_low - H_BASE) / H_BOWL)) + PARAMS["handle_out_span"]

# 用双侧对称铆钉座连接弧形提环（嵌入外壁约 1.5mm，不穿透内壁）
boss_front = (
    cq.Workplane("YZ", origin=(x_wall_at_boss - T * 0.5, y_half, z_mount))
    .circle(PARAMS["boss_radius"] * 0.85)
    .extrude(T * 0.5 + 5.5)
)
boss_back = boss_front.mirror("XZ")

# 在略微外倾的局部平面上用三点圆弧构造解析环面提手（相比 3D spline 更快更稳健）
dx_tilt = x_low - x_root
dz_tilt = z_low - z_mount
tilt_len = math.hypot(dx_tilt, dz_tilt)
# 平面局部 X 轴沿全局 +Y（左右跨度），局部 Y 轴 = normal × xDir = (-nz, 0, nx) = (dx_tilt, 0, dz_tilt) 向下向外斜展
handle_plane = cq.Plane(
    origin=(x_root, 0.0, z_mount),
    xDir=(0.0, 1.0, 0.0),
    normal=(dz_tilt / tilt_len, 0.0, -dx_tilt / tilt_len),
)
path_wp = (
    cq.Workplane(handle_plane)
    .moveTo(-y_half, 0.0)
    .threePointArc((0.0, tilt_len), (y_half, 0.0))
)
path_wire = path_wp.val()
p0 = path_wire.positionAt(0.0)
t0 = path_wire.tangentAt(0.0)

handle_ring_right = (
    cq.Workplane(cq.Plane(origin=p0, normal=t0))
    .circle(WIRE_R)
    .sweep(path_wp, isFrenet=False)
)
right_assembly = handle_ring_right.union(boss_front).union(boss_back)
left_assembly = right_assembly.mirror("YZ")

body = vessel.union(right_assembly).union(left_assembly)

# Step 3 (Refinement): 仅对口沿施加安全圆角
safe_r = min(PARAMS["rim_fillet"], T * 0.28)
if safe_r >= 0.25:
    try:
        body = body.edges(">Z").fillet(safe_r)
    except Exception:
        pass

bb = body.val().BoundingBox()
result = body.translate((
    -(bb.xmin + bb.xmax) / 2.0,
    -(bb.ymin + bb.ymax) / 2.0,
    -bb.zmin,
))
