"""通用原语参考：布尔合并与切割、多面孔阵（Array）、加强筋与选择性倒角。"""

import cadquery as cq

PARAMS = {
    "flange_width": 50.0,     # 角码宽度 (mm)
    "base_length": 50.0,      # 水平底翼长度 (mm)
    "vertical_height": 44.0,  # 竖直立翼高度 (mm)
    "thickness": 6.0,         # 板材厚度 (mm)
    "hole_diameter": 6.5,     # 安装通孔直径 (mm)
    "hole_spacing_x": 26.0,   # 左右孔距 (mm)
    "gusset_thickness": 5.0,  # 中央三角形加强筋厚度 (mm)
    "gusset_size": 22.0,      # 加强筋直角边长 (mm)
    "fillet_radius": 1.5,     # 安全倒圆角半径 (mm)
}

W = PARAMS["flange_width"]
L = PARAMS["base_length"]
H = PARAMS["vertical_height"]
T = PARAMS["thickness"]
D_HOLE = PARAMS["hole_diameter"]
SP_X = min(PARAMS["hole_spacing_x"], W - D_HOLE - 8.0)
G_T = PARAMS["gusset_thickness"]
G_S = min(PARAMS["gusset_size"], L - T - 4.0, H - T - 4.0)

# Step 1 (Sketch -> Extrude & Union): 构造 L 型水平翼与竖直翼并合并
horiz_flange = (
    cq.Workplane("XY")
    .box(W, L, T, centered=(True, True, False))
)
vert_flange = (
    cq.Workplane("XY")
    .box(W, T, H, centered=(True, True, False))
    .translate((0.0, -L / 2.0 + T / 2.0, 0.0))
)
bracket = horiz_flange.union(vert_flange)

# Step 2: 添加中央三角形加强筋（在 YZ 平面绘制并沿 X 对称拉伸，略微嵌入底板防零厚接触）
if G_S > 4.0 and G_T > 1.5:
    y0 = -L / 2.0 + T
    gusset = (
        cq.Workplane("YZ")
        .polyline([
            (y0 - 0.5, T - 0.5),
            (y0 + G_S, T - 0.5),
            (y0 - 0.5, T + G_S),
        ])
        .close()
        .extrude(G_T / 2.0, both=True)
    )
    bracket = bracket.union(gusset)

# Step 3 (Refinement): 布尔钻孔阵列（水平翼 2 孔 + 竖直翼 2 孔，拉伸超出板厚防共面错误）
horiz_hole_y = max(L / 2.0 - (L - T) * 0.42, -L / 2.0 + T + D_HOLE)
for sx in (-SP_X / 2.0, SP_X / 2.0):
    h_cyl = (
        cq.Workplane("XY")
        .circle(D_HOLE / 2.0)
        .extrude(T * 3.0, both=True)
        .translate((sx, horiz_hole_y, T * 0.5))
    )
    bracket = bracket.cut(h_cyl)

vert_hole_z = T + (H - T) * 0.58
for sx in (-SP_X / 2.0, SP_X / 2.0):
    v_cyl = (
        cq.Workplane("XZ")
        .circle(D_HOLE / 2.0)
        .extrude(T * 3.0, both=True)
        .translate((sx, -L / 2.0 + T / 2.0, vert_hole_z))
    )
    bracket = bracket.cut(v_cyl)

# Step 4: 选择性安全倒圆角
safe_r = min(PARAMS["fillet_radius"], T * 0.28)
if safe_r >= 0.3:
    try:
        bracket = bracket.edges("|Z and >Y").fillet(safe_r)
    except Exception:
        pass

# 对齐底面至 Z = 0，XY 中心对齐原点
bb = bracket.val().BoundingBox()
result = bracket.translate((
    -(bb.xmin + bb.xmax) / 2.0,
    -(bb.ymin + bb.ymax) / 2.0,
    -bb.zmin,
))
