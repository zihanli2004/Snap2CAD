"""通用原语参考：薄金属板折弯与铰链支架装配体（严格遵循局部坐标系分件建模：先在平坦局部平面完成全部开孔与折弯，最后统一旋转装配！）。"""

import math
import cadquery as cq

PARAMS = {
    "base_width": 108.0,          # 底座宽度 (mm)
    "base_depth": 108.0,          # 底座深度 (mm)
    "base_thickness": 3.0,        # 薄金属底座厚度 (mm)，真实钣金为 2~4mm，绝非 15~20mm 厚砖！
    "base_corner_r": 32.0,        # 圆方底座大圆角半径 (mm)
    "turntable_dia": 48.0,        # 底座中心圆形旋转转盘直径 (mm)
    "turntable_height": 7.5,      # 旋转转盘高度 (mm)
    "arm_length": 44.0,           # 后置铰链支撑连杆长度 (mm)
    "arm_width": 20.0,            # 支撑连杆宽度 (mm)
    "arm_thickness": 6.0,         # 支撑连杆厚度 (mm)
    "arm_angle_deg": 52.0,        # 连杆向后上方倾角 (deg)
    "plate_width": 74.0,          # 倾斜承托背板宽度 (mm)
    "plate_height": 118.0,        # 倾斜承托背板长度 (mm)
    "plate_thickness": 2.5,       # 钣金背板厚度 (mm)
    "plate_corner_r": 10.0,       # 背板四角圆角 (mm)
    "plate_tilt_deg": 66.0,       # 背板与水平桌面夹角 (deg)
    "top_slot_len": 46.0,         # 背板顶部横向长圆槽长度 (mm)
    "top_slot_h": 8.0,            # 背板顶部横向长圆槽高度 (mm)
    "lower_cut_w": 18.0,          # 背板下部双镂空方孔宽度 (mm)
    "lower_cut_h": 20.0,          # 背板下部双镂空方孔高度 (mm)
    "hook_width": 20.0,           # 底部单个承托爪沿 X 方向宽度 (mm)，必须沿 X 拉伸宽爪，严禁只拉 2mm 成竖直鱼鳍！
    "hook_depth": 16.0,           # 承托爪向前伸出深度 (mm)
    "hook_lip_h": 9.0,            # 承托爪前端向上折弯挡边高度 (mm)
}


def build_base_and_turntable() -> tuple[cq.Workplane, float]:
    """构建薄板圆方底座 + 中心阶梯旋转转盘，返回 (实体, 转盘顶面 Z)。"""
    bt = PARAMS["base_thickness"]
    th = PARAMS["turntable_height"]
    base = (
        cq.Workplane("XY")
        .rect(PARAMS["base_width"], PARAMS["base_depth"])
        .extrude(bt)
        .edges("|Z")
        .fillet(min(PARAMS["base_corner_r"], min(PARAMS["base_width"], PARAMS["base_depth"]) * 0.45))
    )
    # 两级圆盘转台（下嵌入底座 1mm 保证单连通）
    puck_outer = (
        cq.Workplane("XY")
        .workplane(offset=bt - 1.0)
        .circle(PARAMS["turntable_dia"] / 2.0)
        .extrude(th * 0.55 + 1.0)
    )
    puck_inner = (
        cq.Workplane("XY")
        .workplane(offset=bt + th * 0.55 - 1.0)
        .circle(PARAMS["turntable_dia"] * 0.44)
        .extrude(th * 0.45 + 1.0)
    )
    return base.union(puck_outer).union(puck_inner), bt + th


def build_backplate_local() -> cq.Workplane:
    """
    【核心范式：严格局部坐标系建模】
    在平坦的局部坐标系中完成背板全部几何：
    - 局部 X：左右宽度（关于 X=0 对称）
    - 局部 Y：板厚法向（板面位于 Y ∈ [0, T]，-Y 为承托手机的正面，+Y 为背面铰链侧）
    - 局部 Z：沿背板向上长度（Z ∈ [0, H]）
    全部外圆角、3 处贯通镂空槽、底部双折弯承托爪均在平坦状态下一次性精准完成，绝不旋转后再切孔！
    """
    W = PARAMS["plate_width"]
    H = PARAMS["plate_height"]
    T = PARAMS["plate_thickness"]
    cr = min(PARAMS["plate_corner_r"], W * 0.25)

    # 1) 平坦 XZ 圆角矩形薄板（沿 +Y 拉伸厚度 T，底边 Z=0，高度 H）
    # 注意 Workplane("XZ") 局部 X=+X，局部 Y=+Z，法向=-Y，故向 -Y 拉伸再平移或直接用 translate 对齐 Y∈[0, T]
    plate = (
        cq.Workplane("XZ")
        .center(0.0, H / 2.0)
        .rect(W, H)
        .extrude(T)
        .translate((0.0, T, 0.0))
        .edges("|Y")
        .fillet(cr)
    )

    # 2) 在平坦局部平面上切出 3 处完全贯穿 Y 方向的镂空槽（刀具覆盖 Y∈[-5, T+5]，100% 必切穿，绝不空切！）
    top_slot = (
        cq.Workplane("XZ")
        .workplane(offset=-5.0)
        .center(0.0, H - 13.0)
        .slot2D(PARAMS["top_slot_len"], PARAMS["top_slot_h"])
        .extrude(T + 10.0)
    )
    # 下部左右对称双镂空圆角方孔
    lc_x = W * 0.25
    lc_z = 36.0
    lower_left = (
        cq.Workplane("XZ")
        .workplane(offset=-5.0)
        .center(-lc_x, lc_z)
        .rect(PARAMS["lower_cut_w"], PARAMS["lower_cut_h"])
        .extrude(T + 10.0)
        .edges("|Y")
        .fillet(2.5)
    )
    lower_right = (
        cq.Workplane("XZ")
        .workplane(offset=-5.0)
        .center(lc_x, lc_z)
        .rect(PARAMS["lower_cut_w"], PARAMS["lower_cut_h"])
        .extrude(T + 10.0)
        .edges("|Y")
        .fillet(2.5)
    )
    plate = plate.cut(top_slot).cut(lower_left).cut(lower_right)

    # 3) 底部左右双向上折弯 U/L 型承托爪（留出中间充电线避让缺口）：
    # 在 YZ 截面绘制 L/J 折弯轮廓（局部 x=+Y, 局部 y=+Z），沿 +X 拉伸 hook_width（20mm 宽爪！）
    hd = PARAMS["hook_depth"]
    hl = PARAMS["hook_lip_h"]
    hook_profile_yz = [
        (0.0, 2.0),           # 与背板底面重合嵌入 2mm
        (T, 2.0),
        (T, 0.0),
        (-hd, 0.0),           # 向前 (-Y) 水平伸出承托手机底部
        (-hd - T, hl),        # 前端向上微微外张折弯挡边
        (-hd - T + T, hl + 1.0),
        (-hd + T * 0.6, T),
        (0.0, T),
    ]
    hw = PARAMS["hook_width"]
    gap_half = max(10.0, (W - 2.0 * hw) / 2.0)
    hook_right = (
        cq.Workplane("YZ")
        .workplane(offset=gap_half)
        .polyline(hook_profile_yz)
        .close()
        .extrude(hw)
    )
    hook_left = hook_right.mirror("YZ")

    # 4) 背板背面 (+Y) 的铰链双耳座（在局部坐标与背板紧密贴合并嵌入 1mm）
    hinge_z = 34.0
    ear_h = 18.0
    ear_d = 14.0
    ear_t = 4.0
    ear_offset = PARAMS["arm_width"] / 2.0 + ear_t / 2.0
    ear_r = (
        cq.Workplane("XY")
        .box(ear_t, ear_d + 2.0, ear_h, centered=(True, False, True))
        .translate((ear_offset, T - 1.5, hinge_z))
    )
    ear_l = ear_r.mirror("YZ")
    pin_top = (
        cq.Workplane("YZ")
        .workplane(offset=-(ear_offset + ear_t / 2.0 + 1.0))
        .center(T + ear_d * 0.65, hinge_z)
        .circle(3.5)
        .extrude(2.0 * (ear_offset + ear_t / 2.0 + 1.0))
    )

    return plate.union(hook_right).union(hook_left).union(ear_r).union(ear_l).union(pin_top)


def build_hinge_arm(z_turntable_top: float) -> tuple[cq.Workplane, tuple[float, float, float]]:
    """构建从转盘中心向后上方倾斜伸出的铰链支撑连杆与下铰链轴，返回 (连杆实体, 上铰链中心点)。"""
    al = PARAMS["arm_length"]
    aw = PARAMS["arm_width"]
    at = PARAMS["arm_thickness"]
    ang = math.radians(PARAMS["arm_angle_deg"])

    # 下铰链底座（嵌入转盘 2mm）
    lower_y = 6.0
    lower_z = z_turntable_top + 6.0
    clevis = (
        cq.Workplane("XY")
        .box(aw + 8.0, 14.0, 12.0, centered=(True, True, False))
        .translate((0.0, lower_y, z_turntable_top - 2.0))
    )
    pin_bot = (
        cq.Workplane("YZ")
        .workplane(offset=-(aw / 2.0 + 5.0))
        .center(lower_y, lower_z)
        .circle(3.8)
        .extrude(aw + 10.0)
    )

    # 沿连杆局部 Z 轴构建直连杆，绕 X 轴向后 (+Y) 倾斜
    dy_top = al * math.cos(ang)
    dz_top = al * math.sin(ang)
    arm_tilt = 90.0 - PARAMS["arm_angle_deg"]
    arm = (
        cq.Workplane("XY")
        .box(aw, at, al + 8.0, centered=(True, True, False))
        .translate((0.0, 0.0, -4.0))
        .rotate((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), -arm_tilt)
        .translate((0.0, lower_y, lower_z))
    )
    top_joint = (0.0, lower_y + dy_top, lower_z + dz_top)
    return clevis.union(pin_bot).union(arm), top_joint


# Step 1~3: 分件局部建模后统一进行一次刚体旋转与平移装配
base_unit, z_top = build_base_and_turntable()
arm_unit, (jx, jy, jz) = build_hinge_arm(z_top)

backplate_local = build_backplate_local()
# 将背板背面铰链点 (0, T + 9.1, 34) 绕 X 轴向后倾斜至与桌面夹角 plate_tilt_deg，并精确对齐到连杆上铰链中心 (jx, jy, jz)
hinge_local_y = PARAMS["plate_thickness"] + 14.0 * 0.65
hinge_local_z = 34.0
rot_deg = -(90.0 - PARAMS["plate_tilt_deg"])
rad = math.radians(rot_deg)
# 绕 X 轴旋转公式: y' = y*cos - z*sin, z' = y*sin + z*cos
hy_rot = hinge_local_y * math.cos(rad) - hinge_local_z * math.sin(rad)
hz_rot = hinge_local_y * math.sin(rad) + hinge_local_z * math.cos(rad)

backplate_assembled = (
    backplate_local
    .rotate((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), rot_deg)
    .translate((jx, jy - hy_rot, jz - hz_rot))
)

body = base_unit.union(arm_unit).union(backplate_assembled)

bb = body.val().BoundingBox()
result = body.translate((
    -(bb.xmin + bb.xmax) / 2.0,
    -(bb.ymin + bb.ymax) / 2.0,
    -bb.zmin,
))
