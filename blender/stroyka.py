"""Стройка в 3D: всё, что растёт, строится и показывает «как устроено» — для роликов о строительстве и недвижимости.

Подключается после osnova.py (см. примеры/дом-печать/shots.py). Что есть:
- ДОМ НА 3D-ПРИНТЕРЕ: путь печати по слоям (PrintPlan) → стены растут валиком (Geometry Nodes, узел PROGRESS);
  принтер-портал едет так, что сопло всегда на кончике свежего валика. Проёмы окон и двери, пояс, перемычки, крыша, окна.
- МНОГОЭТАЖКА: монолитный каркас — плиты и колонны, этажи появляются по очереди (tower()).
- КЛАДКА: кирпичная стена ряд за рядом (brick_wall(), можно «выкладывать» по времени).
- РАЗРЕЗ СТЕНЫ «ПИРОГ»: слои (кладка, утеплитель, штукатурка…) разъезжаются и подписываются (wall_layers()).
- ФУНДАМЕНТ: котлован, арматурная сетка, заливка бетона снизу вверх (foundation()).
- ОКРУЖЕНИЕ СТРОЙКИ: кучи песка/щебня (mound), мешки, клубы пыли (puff), ферма (truss), модели техники (crane/mixer).
Размеры в метрах, фасад (дверь) смотрит в −Y.
"""
import bpy, bmesh, math, bisect, os, importlib.util
from mathutils import Vector, Matrix

_s = importlib.util.spec_from_file_location("osnova", os.path.join(os.path.dirname(os.path.abspath(__file__)), "osnova.py"))
os_ = importlib.util.module_from_spec(_s); _s.loader.exec_module(os_)
pbr, concrete_mat, _obj, _box, _cyl_between, keyed, ease, ease_out = (os_.pbr, os_.concrete_mat, os_._obj, os_._box,
                                                                      os_._cyl_between, os_.keyed, os_.ease, os_.ease_out)

# ================= ДОМ НА 3D-ПРИНТЕРЕ =================
# план дома (меняй через configure(...) до build_*)
W, D = 12.0, 8.4            # по осям стен
R_SMALL, R_BIG = 0.3, 2.6   # скругление углов; передний правый угол — большая дуга
SLAB_TOP = 0.30
LH = 0.04                   # высота слоя
WALL_H = 2.80
NL = int(round(WALL_H / LH))
OFF = 0.135                 # полутолщина стены по осям валиков
BEAD_R = 0.026
ZIG = 0.095                 # зигзаг между оболочками
STEP = 0.10                 # шаг точек пути
OPENINGS = [  # (x, y) центр на оси стены, полуширина, z низ, z верх (над плитой)
    ((-3.4, -D / 2), 0.50, 0.0, 2.10),   # дверь
    ((-0.6, -D / 2), 0.85, 0.85, 2.10),
    ((W / 2, 1.2), 0.75, 0.85, 2.10),
    ((2.6, D / 2), 0.85, 0.85, 2.10),
    ((-2.6, D / 2), 0.85, 0.85, 2.10),
    ((-W / 2, 0.4), 0.75, 0.85, 2.10),
]
INNER_X = -1.2
INNER_DOOR = (0.6, 1.6)


def configure(**kw):
    """configure(W=10, D=8, WALL_H=3.0, OPENINGS=[...]) — свой дом. Вызывать до построения."""
    g = globals()
    for k, v in kw.items(): g[k] = v
    g["NL"] = int(round(g["WALL_H"] / g["LH"]))


def centerline():
    """Замкнутая ось внешней стены против часовой: список (x, y, tx, ty)."""
    hw, hd = W / 2, D / 2
    r = R_SMALL; R = R_BIG
    segs = [('L', (-hw + r, -hd), (hw - R, -hd)), ('A', (hw - R, -hd + R), R, -90, 0),
            ('L', (hw, -hd + R), (hw, hd - r)), ('A', (hw - r, hd - r), r, 0, 90),
            ('L', (hw - r, hd), (-hw + r, hd)), ('A', (-hw + r, hd - r), r, 90, 180),
            ('L', (-hw, hd - r), (-hw, -hd + r)), ('A', (-hw + r, -hd + r), r, 180, 270)]
    pts = []
    for sg in segs:
        if sg[0] == 'L':
            A, B = Vector(sg[1]), Vector(sg[2]); L = (B - A).length; n = max(1, int(L / STEP))
            t = (B - A).normalized()
            for i in range(n): p = A + (B - A) * (i / n); pts.append((p.x, p.y, t.x, t.y))
        else:
            c, rr, a0, a1 = Vector(sg[1]), sg[2], math.radians(sg[3]), math.radians(sg[4])
            n = max(2, int(rr * abs(a1 - a0) / STEP))
            for i in range(n):
                a = a0 + (a1 - a0) * i / n
                pts.append((c.x + rr * math.cos(a), c.y + rr * math.sin(a), -math.sin(a), math.cos(a)))
    return pts


def in_opening(x, y, zrel, margin=0.0):
    for (cx, cy), hw_, z0, z1 in OPENINGS:
        if z0 <= zrel < z1 and math.hypot(x - cx, y - cy) < hw_ + margin: return True
    return False


def layer_paths(k, loop):
    """Пути печати слоя k по порядку: список полилиний [(x,y,z), …]."""
    z = SLAB_TOP + (k + 0.5) * LH
    zrel = k * LH
    n = len(loop)
    mask = [in_opening(p[0], p[1], zrel) for p in loop]
    paths = []
    def off(p, d): return (p[0] + p[3] * d, p[1] - p[2] * d, z)
    def zig(run): return [off(loop[i], ZIG if j % 2 == 0 else -ZIG) for j, i in enumerate(run[::3])]
    if not any(mask):
        idx = list(range(n)) + [0]
        paths += [[off(loop[i], OFF) for i in idx], [off(loop[i], -OFF) for i in idx], zig(idx)]
    else:
        start = next(i for i in range(n) if mask[i])
        runs, cur = [], []
        for j in range(1, n + 1):
            i = (start + j) % n
            if mask[i]:
                if cur: runs.append(cur); cur = []
            else: cur.append(i)
        if cur: runs.append(cur)
        for run in runs:
            if len(run) < 2: continue
            outer = [off(loop[i], OFF) for i in run]
            inner = [off(loop[i], -OFF) for i in reversed(run)]
            paths.append(outer + inner + [outer[0]]); paths.append(zig(run))
    if INNER_X is not None:   # внутренняя стена (тоньше, без зигзага)
        y0, y1 = -D / 2 + OFF + 0.05, D / 2 - OFF - 0.05
        ys = [y0 + i * STEP for i in range(int((y1 - y0) / STEP) + 1)]
        pieces, cur = [], []
        for y in ys:
            if INNER_DOOR[0] < y < INNER_DOOR[1] and zrel < 2.1:
                if cur: pieces.append(cur); cur = []
            else: cur.append(y)
        if cur: pieces.append(cur)
        for pc in pieces:
            a = [(INNER_X + 0.09, y, z) for y in pc]; b = [(INNER_X - 0.09, y, z) for y in reversed(pc)]
            paths.append(a + b + [a[0]])
    return paths


class PrintPlan:
    """Все точки печати с временем t (номер слоя + доля пути слоя, переезды включены). nozzle(P) — где сопло при прогрессе P."""
    def __init__(self):
        loop = centerline()
        self.pts, self.t, self.edges = [], [], []
        for k in range(NL):
            paths = layer_paths(k, loop)
            seq, prev = [], None
            for p in paths:
                if prev is not None: seq.append(('travel', prev, p[0]))
                seq.append(('print', p)); prev = p[-1]
            total = 0.0
            for s in seq:
                if s[0] == 'travel': total += (Vector(s[2]) - Vector(s[1])).length
                else: total += sum((Vector(b) - Vector(a)).length for a, b in zip(s[1], s[1][1:]))
            acc = 0.0
            for s in seq:
                if s[0] == 'travel':
                    acc += (Vector(s[2]) - Vector(s[1])).length; continue
                p = s[1]
                for j, q in enumerate(p):
                    if j: acc += (Vector(q) - Vector(p[j - 1])).length
                    self.pts.append(q); self.t.append(k + acc / total)
                    if j: self.edges.append((len(self.pts) - 2, len(self.pts) - 1))

    def nozzle(self, P):
        if P <= 0: return Vector(self.pts[0])
        i = bisect.bisect_left(self.t, P)
        if i >= len(self.t): return Vector(self.pts[-1])
        a, b = self.t[i - 1], self.t[i]
        f = 0 if b == a else (P - a) / (b - a)
        return Vector(self.pts[i - 1]).lerp(Vector(self.pts[i]), f)


def build_walls(plan, name="WALLS"):
    """Стены из пути печати. Узел PROGRESS (в слоях): всё, что напечатано позже, удалено; остаток → валик-труба.
    (В Blender 5.x ключ на вход модификатора не ставится — ключи на узел Value внутри группы. После Curve to Mesh
    материал теряется — Set Material в конце обязателен.)"""
    me = bpy.data.meshes.new(name)
    me.from_pydata(plan.pts, plan.edges, [])
    at = me.attributes.new("t", 'FLOAT', 'POINT'); at.data.foreach_set("value", plan.t)
    o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o)
    ng = bpy.data.node_groups.new("print", 'GeometryNodeTree')
    ng.interface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    ng.interface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N = ng.nodes; Lk = ng.links.new
    gi = N.new("NodeGroupInput"); go = N.new("NodeGroupOutput")
    na = N.new("GeometryNodeInputNamedAttribute"); na.data_type = 'FLOAT'; na.inputs["Name"].default_value = "t"
    pv = N.new("ShaderNodeValue"); pv.name = "PROGRESS"; pv.outputs[0].default_value = 0.0
    gt = N.new("FunctionNodeCompare"); gt.data_type = 'FLOAT'; gt.operation = 'GREATER_THAN'
    Lk(na.outputs[0], gt.inputs[0]); Lk(pv.outputs[0], gt.inputs[1])
    dl = N.new("GeometryNodeDeleteGeometry"); dl.domain = 'POINT'
    Lk(gi.outputs[0], dl.inputs["Geometry"]); Lk(gt.outputs[0], dl.inputs["Selection"])
    sub = N.new("ShaderNodeMath"); sub.operation = 'SUBTRACT'; Lk(pv.outputs[0], sub.inputs[0]); Lk(na.outputs[0], sub.inputs[1])
    mr = N.new("ShaderNodeMapRange"); mr.inputs[1].default_value = 0.0; mr.inputs[2].default_value = 1.5
    mr.inputs[3].default_value = 1.0; mr.inputs[4].default_value = 0.0; Lk(sub.outputs[0], mr.inputs[0])
    stw = N.new("GeometryNodeStoreNamedAttribute"); stw.data_type = 'FLOAT'; stw.domain = 'POINT'
    stw.inputs["Name"].default_value = "wet"
    Lk(dl.outputs[0], stw.inputs["Geometry"]); Lk(mr.outputs[0], stw.inputs["Value"])
    m2c = N.new("GeometryNodeMeshToCurve"); Lk(stw.outputs[0], m2c.inputs["Mesh"])
    circ = N.new("GeometryNodeCurvePrimitiveCircle"); circ.inputs["Resolution"].default_value = 8
    circ.inputs["Radius"].default_value = BEAD_R
    c2m = N.new("GeometryNodeCurveToMesh")
    Lk(m2c.outputs[0], c2m.inputs["Curve"]); Lk(circ.outputs["Curve"], c2m.inputs["Profile Curve"])
    if "Fill Caps" in c2m.inputs: c2m.inputs["Fill Caps"].default_value = True
    ss = N.new("GeometryNodeSetShadeSmooth"); Lk(c2m.outputs[0], ss.inputs["Geometry"])
    cm = concrete_mat(wet=True)
    sm = N.new("GeometryNodeSetMaterial"); sm.inputs["Material"].default_value = cm
    Lk(ss.outputs[0], sm.inputs["Geometry"]); Lk(sm.outputs[0], go.inputs[0])
    md = o.modifiers.new("print", 'NODES'); md.node_group = ng
    o.data.materials.append(cm)
    return o, md


def set_progress(md, N, fn):
    """Прогресс печати по кадрам: fn(u) → слои (0..NL), u = 0..1 по шоту. Ключ на каждый кадр, линейно."""
    sock = md.node_group.nodes["PROGRESS"].outputs[0]
    for f in range(1, N + 1):
        sock.default_value = fn((f - 1) / max(1, N - 1)); sock.keyframe_insert("default_value", frame=f)
    ad = md.node_group.animation_data
    if ad and ad.action:
        for fc in os_._fcurves(ad.action):
            for k in fc.keyframe_points: k.interpolation = 'LINEAR'


def build_slab():
    """Плита фундамента под дом."""
    bm = bmesh.new(); _box(bm, (0, 0, (SLAB_TOP - 0.1) / 2), (W + 0.9, D + 0.9, SLAB_TOP + 0.1))
    o = _obj("SLAB", bm, concrete_mat("slab", (0.3, 0.29, 0.28)))
    bv = o.modifiers.new("bevel", 'BEVEL'); bv.width = 0.03; bv.segments = 2
    return o


GX, GY, GZ = 7.6, 5.8, 4.6   # принтер: оси башен по X/Y, высота рельсов
TOWER_YS = (-GY, 0.0, GY)


def truss(bm, A, B, size=0.45, step=0.55, rc=0.045, rd=0.022):
    """Ферма квадратного сечения от A до B: 4 пояса + диагонали (башни, мосты, стрелы, опоры)."""
    A, B = Vector(A), Vector(B); d = (B - A); L = d.length; z = d.normalized()
    up = Vector((0, 0, 1)) if abs(z.z) < 0.9 else Vector((1, 0, 0))
    x = z.cross(up).normalized(); y = z.cross(x).normalized(); h = size / 2
    corners = [x * h + y * h, -x * h + y * h, -x * h - y * h, x * h - y * h]
    for c in corners: _cyl_between(bm, A + c, B + c, rc)
    n = max(1, int(L / step))
    for i in range(n):
        p0 = A + d * (i / n); p1 = A + d * ((i + 1) / n)
        for j in range(4):
            c0, c1 = corners[j], corners[(j + 1) % 4]
            if i % 2 == 0: _cyl_between(bm, p0 + c0, p1 + c1, rd, 6)
            else: _cyl_between(bm, p0 + c1, p1 + c0, rd, 6)
            _cyl_between(bm, p0 + c0, p0 + c1, rd, 6)


def build_printer():
    """Принтер-портал. Возвращает (root, MOVE_Y мост, MOVE_X каретка, MOVE_Z мачта с соплом)."""
    yel, _ = pbr("printer_yellow", (0.85, 0.52, 0.04), 0.38, 0.2)
    dark, _ = pbr("printer_dark", (0.03, 0.03, 0.035), 0.45, 0.6)
    steel, _ = pbr("printer_steel", (0.6, 0.6, 0.62), 0.25, 1.0)
    rubber, _ = pbr("hose", (0.02, 0.02, 0.02), 0.6)
    root = bpy.data.objects.new("PRINTER", None); bpy.context.scene.collection.objects.link(root)
    bm = bmesh.new()
    for sx in (-1, 1):
        for y in TOWER_YS: truss(bm, (sx * GX, y, 0.0), (sx * GX, y, GZ), 0.5, 0.55)
    _obj("PR_TOWERS", bm, yel, root)
    bm = bmesh.new()
    for sx in (-1, 1):
        for y in TOWER_YS: _box(bm, (sx * GX, y, 0.04), (0.9, 0.9, 0.08))
    _obj("PR_FEET", bm, dark, root)
    bm = bmesh.new()
    for sx in (-1, 1): truss(bm, (sx * GX, -GY - 0.4, GZ + 0.25), (sx * GX, GY + 0.4, GZ + 0.25), 0.5, 0.6)
    _obj("PR_RAILS", bm, yel, root)
    bm = bmesh.new()
    for sx in (-1, 1): _box(bm, (sx * GX, 0, GZ + 0.55), (0.18, 2 * GY + 0.8, 0.1))
    _obj("PR_RAILTOP", bm, steel, root)
    my = bpy.data.objects.new("MOVE_Y", None); bpy.context.scene.collection.objects.link(my); my.parent = root
    bm = bmesh.new(); truss(bm, (-GX - 0.3, 0, GZ + 0.95), (GX + 0.3, 0, GZ + 0.95), 0.6, 0.6)
    _obj("PR_BRIDGE", bm, yel, my)
    bm = bmesh.new()
    for sx in (-1, 1): _box(bm, (sx * GX, 0, GZ + 0.75), (0.7, 0.9, 0.35))
    _obj("PR_TROLLEYS", bm, dark, my)
    mx = bpy.data.objects.new("MOVE_X", None); bpy.context.scene.collection.objects.link(mx); mx.parent = my
    bm = bmesh.new(); _box(bm, (0, 0, GZ + 0.95), (0.9, 1.0, 0.9)); _obj("PR_CARRIAGE", bm, dark, mx)
    bm = bmesh.new(); _box(bm, (0, -0.55, GZ + 1.1), (0.7, 0.12, 0.45)); _obj("PR_CARR_PLATE", bm, yel, mx)
    mz = bpy.data.objects.new("MOVE_Z", None); bpy.context.scene.collection.objects.link(mz); mz.parent = mx
    bm = bmesh.new(); _box(bm, (0, 0, 2.9), (0.22, 0.22, 5.2)); _obj("PR_MAST", bm, steel, mz)
    bm = bmesh.new()
    g = bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=0.04, radius2=0.12, depth=0.28)
    bmesh.ops.translate(bm, vec=(0, 0, 0.18), verts=g["verts"]); _box(bm, (0, 0, 0.5), (0.3, 0.3, 0.4))
    _obj("PR_HEAD", bm, dark, mz)
    cu = bpy.data.curves.new("hose", 'CURVE'); cu.dimensions = '3D'; cu.bevel_depth = 0.05; cu.bevel_resolution = 3
    sp = cu.splines.new('BEZIER'); sp.bezier_points.add(2)
    for bp, co in zip(sp.bezier_points, [(0.25, 0, 0.75), (0.5, 0.3, 2.6), (0.35, 0.2, 5.6)]):
        bp.co = co; bp.handle_left_type = bp.handle_right_type = 'AUTO'
    ho = bpy.data.objects.new("PR_HOSE", cu); bpy.context.scene.collection.objects.link(ho); ho.parent = mz; cu.materials.append(rubber)
    return root, my, mx, mz


def animate_printer(plan, printer, N, fn, lift=-0.004):
    """Сопло едет по тому же пути и прогрессу fn(u), что и стены, — всегда на кончике свежего валика."""
    _, my, mx, mz = printer
    for f in range(1, N + 1):
        p = plan.nozzle(fn((f - 1) / max(1, N - 1)))
        my.location = (0, p.y, 0); mx.location = (p.x, 0, 0); mz.location = (0, 0, p.z + BEAD_R + lift)
        for o in (my, mx, mz): o.keyframe_insert("location", frame=f)
    for o in (my, mx, mz): os_.linear(o)


def build_openings_fill(glow=0.0):
    """Рамы, стёкла, дверь в проёмах. glow>0 — тёплый свет в окнах (вечер). Возвращает (объекты, узел BSDF стекла)."""
    frame_m, _ = pbr("pvc", (0.85, 0.85, 0.83), 0.35)
    glass_m, gb = pbr("glass", (0.12, 0.16, 0.18), 0.05, 0.0, (1.0, 0.62, 0.3), glow)
    door_m, _ = pbr("door", (0.18, 0.1, 0.05), 0.5)
    objs = []
    for (cx, cy), hw_, z0, z1 in OPENINGS:
        horiz = abs(abs(cy) - D / 2) < 0.01
        bm = bmesh.new(); zc = SLAB_TOP + (z0 + z1) / 2; hh = (z1 - z0)
        sx, sy = (2 * hw_, 0.08) if horiz else (0.08, 2 * hw_)
        if z0 == 0.0:
            _box(bm, (cx, cy, zc), (sx * 0.98 if horiz else 0.07, 0.07 if horiz else sy * 0.98, hh))
            objs.append(_obj("DOOR", bm, door_m)); continue
        t = 0.07
        if horiz:
            for dz in (-hh / 2 + t / 2, hh / 2 - t / 2): _box(bm, (cx, cy, zc + dz), (sx, 0.1, t))
            for dx in (-hw_ + t / 2, hw_ - t / 2, 0): _box(bm, (cx + dx, cy, zc), (t, 0.1, hh))
        else:
            for dz in (-hh / 2 + t / 2, hh / 2 - t / 2): _box(bm, (cx, cy, zc + dz), (0.1, sy, t))
            for dy in (-hw_ + t / 2, hw_ - t / 2, 0): _box(bm, (cx, cy + dy, zc), (0.1, t, hh))
        fr = _obj("WIN_FRAME", bm, frame_m)
        bm = bmesh.new(); _box(bm, (cx, cy, zc), (sx - 0.05 if horiz else 0.02, 0.02 if horiz else sy - 0.05, hh - 0.05))
        _obj("WIN_GLASS", bm, glass_m, fr)
        objs.append(fr)
    return objs, gb


def build_lintels():
    m = concrete_mat("lintel", (0.3, 0.29, 0.28)); objs = []
    for (cx, cy), hw_, z0, z1 in OPENINGS:
        horiz = abs(abs(cy) - D / 2) < 0.01
        bm = bmesh.new(); z = SLAB_TOP + z1 + 0.1
        _box(bm, (cx, cy, z), ((2 * hw_ + 0.5), 0.3, 0.2) if horiz else (0.3, 2 * hw_ + 0.5, 0.2))
        objs.append(_obj("LINTEL", bm, m))
    return objs


def build_belt(mat=None):
    """Монолитный армопояс поверх стен."""
    loop = centerline(); z0 = SLAB_TOP + NL * LH
    bm = bmesh.new(); V = []
    for p in loop:
        nx, ny = p[3], -p[2]
        xo, yo, xi, yi = p[0] + nx * 0.18, p[1] + ny * 0.18, p[0] - nx * 0.18, p[1] - ny * 0.18
        V.append([bm.verts.new((xo, yo, z0)), bm.verts.new((xo, yo, z0 + 0.25)), bm.verts.new((xi, yi, z0 + 0.25)), bm.verts.new((xi, yi, z0))])
    n = len(loop)
    for i in range(n):
        a, b = V[i], V[(i + 1) % n]
        for j in range(4): bm.faces.new((a[j], b[j], b[(j + 1) % 4], a[(j + 1) % 4]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _obj("BELT", bm, mat or concrete_mat("belt", (0.32, 0.31, 0.3)))


def roof_mat(color=(0.05, 0.055, 0.06)):
    m = bpy.data.materials.new("roof"); m.use_nodes = True; nt = m.node_tree; L = nt.links.new
    b = nt.nodes["Principled BSDF"]; b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Metallic"].default_value = 0.7; b.inputs["Roughness"].default_value = 0.4
    tc = nt.nodes.new("ShaderNodeTexCoord"); sep = nt.nodes.new("ShaderNodeSeparateXYZ"); L(tc.outputs["Object"], sep.inputs[0])
    wv = nt.nodes.new("ShaderNodeMath"); wv.operation = 'SINE'
    mul = nt.nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'; mul.inputs[1].default_value = 2 * math.pi / 0.25
    L(sep.outputs[0], mul.inputs[0]); L(mul.outputs[0], wv.inputs[0])
    bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.6; bump.inputs["Distance"].default_value = 0.03
    L(wv.outputs[0], bump.inputs["Height"]); L(bump.outputs[0], b.inputs["Normal"])
    return m


def build_roof(pitch_deg=24):
    """Двускатная крыша (конёк по X) из двух половин — их можно опускать краном по одной. Возвращает (левая, правая, фронтоны)."""
    z0 = SLAB_TOP + NL * LH + 0.25; ov = 0.45; pitch = math.radians(pitch_deg)
    hy = D / 2 + 0.2 + ov; rise = math.tan(pitch) * (D / 2 + 0.2)
    m = roof_mat(); halves = []
    for side in (-1, 1):
        bm = bmesh.new(); L_ = W / 2 + 0.2 + ov
        y_out = side * hy; z_out = z0 - math.tan(pitch) * ov
        v = [bm.verts.new(c) for c in ((-L_, 0, z0 + rise), (L_, 0, z0 + rise), (L_, y_out, z_out), (-L_, y_out, z_out))]
        f = bm.faces.new(v if side > 0 else v[::-1])
        ex = bmesh.ops.extrude_face_region(bm, geom=[f])
        bmesh.ops.translate(bm, vec=(0, 0, 0.12), verts=[e for e in ex["geom"] if isinstance(e, bmesh.types.BMVert)])
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        halves.append(_obj("ROOF_" + ("L" if side < 0 else "R"), bm, m))
    bm = bmesh.new()
    for sx in (-1, 1):
        x = sx * (W / 2)
        v = [bm.verts.new(c) for c in ((x, -D / 2 - 0.15, z0), (x, D / 2 + 0.15, z0), (x, 0, z0 + rise))]
        f = bm.faces.new(v); ex = bmesh.ops.extrude_face_region(bm, geom=[f])
        bmesh.ops.translate(bm, vec=(-sx * 0.3, 0, 0), verts=[e for e in ex["geom"] if isinstance(e, bmesh.types.BMVert)])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    gab = _obj("GABLES", bm, concrete_mat("gable", (0.34, 0.33, 0.31)))
    return halves[0], halves[1], gab


def interior_lights(energy=60.0):
    """Тёплый свет внутри дома (вечерние кадры: окна светятся)."""
    ls = []
    for x, y in ((-3.5, -1.5), (2.5, -1.5), (2.5, 2.2), (-3.5, 2.2)):
        d = bpy.data.lights.new("in", 'POINT'); d.energy = energy; d.color = (1.0, 0.68, 0.38); d.shadow_soft_size = 0.4
        o = bpy.data.objects.new("IN_LIGHT", d); bpy.context.scene.collection.objects.link(o)
        o.location = (x, y, SLAB_TOP + 2.2); ls.append(o)
    return ls


def finished_house(roof=True, windows=True, glow=0.0):
    """Готовый дом целиком (стены нужно построить отдельно и поставить PROGRESS = NL)."""
    out = {"lintels": build_lintels(), "belt": build_belt()}
    if roof: out["roof"] = build_roof()
    if windows: out["windows"], out["glass"] = build_openings_fill(glow)
    return out


# ================= МНОГОЭТАЖКА (монолитный каркас) =================
def tower(floors=9, w=18.0, d=12.0, h=3.0, loc=(0, 0, 0), cols=(4, 3), facade=False):
    """Каркас: на каждом этаже плита + колонны. Возвращает список этажей [объект этажа] — анимируй grow_floors().
    facade=True — на этаже ещё и навесной фасад (стекло) — для «готового» вида."""
    conc = concrete_mat("tower_conc", (0.33, 0.32, 0.30))
    glass, _ = pbr("tower_glass", (0.08, 0.12, 0.15), 0.08, 0.6)
    root = bpy.data.objects.new("TOWER", None); bpy.context.scene.collection.objects.link(root); root.location = loc
    out = []
    for k in range(floors):
        z = k * h
        bm = bmesh.new()
        _box(bm, (0, 0, z + h - 0.11), (w, d, 0.22))                      # плита перекрытия
        for i in range(cols[0]):
            for j in range(cols[1]):
                x = -w / 2 + 0.4 + i * (w - 0.8) / (cols[0] - 1); y = -d / 2 + 0.4 + j * (d - 0.8) / (cols[1] - 1)
                _box(bm, (x, y, z + (h - 0.22) / 2), (0.4, 0.4, h - 0.22))
        fl = _obj(f"FLOOR_{k + 1:02d}", bm, conc, root)
        if facade:
            bm = bmesh.new(); t = 0.05
            for (cx, cy, sx, sy) in ((0, -d / 2, w, t), (0, d / 2, w, t), (-w / 2, 0, t, d), (w / 2, 0, t, d)):
                _box(bm, (cx, cy, z + (h - 0.22) / 2), (sx, sy, h - 0.3))
            _obj(f"FACADE_{k + 1:02d}", bm, glass, fl)
        fl["z"] = z; out.append(fl)
    if floors:
        bm = bmesh.new(); _box(bm, (0, 0, -0.3), (w + 1.2, d + 1.2, 0.6))
        _obj("TOWER_BASE", bm, conc, root)
    return out


def grow_floors(floors, f0, f1, drop=2.0):
    """Этажи появляются по очереди с f0 по f1: каждый «опускается» на место с высоты drop (ease)."""
    n = len(floors); span = max(1, f1 - f0)
    for k, fl in enumerate(floors):
        a = f0 + int(span * k / n); b = a + max(4, int(span / n))
        fl.hide_render = True; fl.keyframe_insert("hide_render", frame=1)
        fl.hide_render = False; fl.keyframe_insert("hide_render", frame=a)
        base = fl.location.copy()
        for f in range(a, b + 1):
            s = ease_out((f - a) / max(1, b - a))
            fl.location = base + Vector((0, 0, drop * (1 - s))); fl.keyframe_insert("location", frame=f)
        for c in fl.children:
            c.hide_render = True; c.keyframe_insert("hide_render", frame=1)
            c.hide_render = False; c.keyframe_insert("hide_render", frame=a)


# ================= КЛАДКА =================
def brick_wall(x0, y0, length=2.4, rows=12, yaw=0.0, color=(0.42, 0.13, 0.06), name="BRICKS"):
    """Кирпичная кладка (250×120×65 мм, перевязка). Возвращает список рядов (объекты) — их можно выкладывать по одному.
    Начало координат — у основания: при повороте «падения» кладка падает, а не улетает вверх."""
    br, _ = pbr(name + "_m", color, 0.85)
    root = bpy.data.objects.new(name, None); bpy.context.scene.collection.objects.link(root)
    piv = Vector((x0 + length / 2, y0, 0.0)); root.location = piv; root.rotation_euler = (0, 0, math.radians(yaw))
    bl, bh, bw = 0.25, 0.065, 0.12; rows_o = []
    for r in range(rows):
        bm = bmesh.new(); off = 0 if r % 2 == 0 else bl / 2
        n = int(length / (bl + 0.01))
        for i in range(n - (r % 2)):
            _box(bm, (x0 + off + i * (bl + 0.01) + bl / 2 - piv.x, 0, r * (bh + 0.01) + bh / 2), (bl, bw, bh))
        rows_o.append(_obj(f"{name}_R{r:02d}", bm, br, root))
    return rows_o


def lay_rows(rows, f0, f1):
    """Ряды кладки появляются по одному с f0 по f1."""
    for k, o in enumerate(rows):
        a = f0 + int((f1 - f0) * k / max(1, len(rows)))
        o.hide_render = True; o.keyframe_insert("hide_render", frame=1)
        o.hide_render = False; o.keyframe_insert("hide_render", frame=a)


# ================= РАЗРЕЗ СТЕНЫ «ПИРОГ» =================
def wall_layers(layers, height=2.0, width=1.6, f0=1, spread_at=None, gap=0.35, name="PIROG"):
    """Разрез стены послойно. layers = [("Кирпич", толщина_м, (r,g,b)), ("Утеплитель", 0.10, …), …] — снаружи внутрь по +Y.
    spread_at=кадр — слои разъезжаются в стороны (вид «взрыв-схема»), у каждого слоя якорь для подписи в монтаже
    (ANCHOR_PIROG_0, _1 …): монтаж ставит выноску «Кирпич 380 мм» (remotion/Vynoska.tsx)."""
    root = bpy.data.objects.new(name, None); bpy.context.scene.collection.objects.link(root)
    y = 0.0; objs = []
    for i, (label, th, col) in enumerate(layers):
        m, _ = pbr(f"{name}_{i}", col, 0.8)
        bm = bmesh.new(); _box(bm, (0, y + th / 2, height / 2), (width, th, height))
        o = _obj(f"{name}_{i}", bm, m, root); o["label"] = label; o["th"] = th
        os_.anchor(f"{name}_{i}", (width / 2, y + th / 2, height * 0.85), parent=o)
        objs.append(o); y += th
    if spread_at:
        for i, o in enumerate(objs):
            keyed(o, "location", [(1, (0, 0, 0)), (spread_at, (0, 0, 0))])
            for f in range(spread_at, spread_at + 18):
                s = ease_out((f - spread_at) / 17)
                o.location = (0, (i - (len(objs) - 1) / 2) * gap * s, 0); o.keyframe_insert("location", frame=f)
    return objs


# ================= ФУНДАМЕНТ =================
def foundation(w=12.0, d=8.0, depth=0.6, f_rebar=1, f_pour=(20, 60), name="FUND"):
    """Котлован → арматурная сетка → бетон заливается снизу вверх. Возвращает (бетон, сетка)."""
    rust, _ = pbr("rebar", (0.16, 0.07, 0.035), 0.55, 0.6)
    bm = bmesh.new(); step = 0.4
    for i in range(int(w / step) + 1):
        x = -w / 2 + i * step
        for z in (-depth + 0.1, -0.1): _cyl_between(bm, (x, -d / 2, z), (x, d / 2, z), 0.008, 6)
    for j in range(int(d / step) + 1):
        y = -d / 2 + j * step
        for z in (-depth + 0.1, -0.1): _cyl_between(bm, (-w / 2, y, z), (w / 2, y, z), 0.008, 6)
    grid = _obj(name + "_REBAR", bm, rust)
    os_.show_from(grid, f_rebar)
    bm = bmesh.new(); _box(bm, (0, 0, 0.5), (w, d, 1.0))
    conc = _obj(name + "_CONC", bm, concrete_mat(name + "_c", (0.28, 0.27, 0.26), wet=False))
    conc.location = (0, 0, -depth)
    keyed(conc, "scale", [(1, (1, 1, 0.001)), (f_pour[0], (1, 1, 0.001))])
    for f in range(f_pour[0], f_pour[1] + 1):
        conc.scale = (1, 1, max(0.001, depth * ease((f - f_pour[0]) / max(1, f_pour[1] - f_pour[0]))))
        conc.keyframe_insert("scale", frame=f)
    return conc, grid


# ================= ОКРУЖЕНИЕ СТРОЙКИ =================
def mound(name, x, y, R, H, mat, seed=0):
    """Куча песка/щебня: сетка-высота с шумом (конус с Displace даёт граненые «шатры» — так не делать)."""
    from mathutils import noise
    bm = bmesh.new(); n = 48; vs = []
    for j in range(n + 1):
        row = []
        for i in range(n + 1):
            u, v = (i / n - 0.5) * 2.4 * R, (j / n - 0.5) * 2.4 * R
            r = math.hypot(u, v) / R
            hgt = H * max(0.0, 1 - r * r) ** 1.3
            hgt += 0.06 * H * noise.noise(Vector((u * 2.2 + seed, v * 2.2, 0.0))) * (1 - min(1, r))
            row.append(bm.verts.new((x + u, y + v, max(0.0, hgt) + 0.01)))
        vs.append(row)
    for j in range(n):
        for i in range(n):
            q = (vs[j][i], vs[j][i + 1], vs[j + 1][i + 1], vs[j + 1][i])
            if max(v.co.z for v in q) > 0.02: bm.faces.new(q)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    o = _obj(name, bm, mat)
    for p_ in o.data.polygons: p_.use_smooth = True
    return o


def site_props(x=9.6, y=-11.2):
    """Песок, щебень, мешки цемента — масштаб и «жизнь» на площадке."""
    sand = concrete_mat("sand", (0.3, 0.22, 0.13)); grav = concrete_mat("gravel", (0.13, 0.125, 0.12))
    bag, _ = pbr("bag", (0.55, 0.52, 0.46), 0.8)
    mound("SAND", x, y, 1.8, 1.2, sand, 1.0); mound("GRAVEL", x - 2.2, y + 1.8, 1.5, 0.95, grav, 7.0)
    bm = bmesh.new()
    for i in range(3):
        for j in range(2):
            for l in range(2 - (j and 1)):
                _box(bm, (x + 1.6 + i * 0.62, y + 1.0 + j * 0.42, 0.11 + l * 0.22), (0.58, 0.4, 0.2))
    _obj("BAGS", bm, bag)


def smoke_mat(name, color=(0.5, 0.48, 0.45), density=2.0):
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; nt.nodes.clear(); L = nt.links.new
    out = nt.nodes.new("ShaderNodeOutputMaterial"); vol = nt.nodes.new("ShaderNodeVolumePrincipled")
    vol.inputs["Color"].default_value = (*color, 1)
    tc = nt.nodes.new("ShaderNodeTexCoord"); nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 4.5
    nz.inputs["Detail"].default_value = 10; nz.inputs["Roughness"].default_value = 0.65
    ln = nt.nodes.new("ShaderNodeVectorMath"); ln.operation = 'LENGTH'; L(tc.outputs["Object"], ln.inputs[0])
    fall = nt.nodes.new("ShaderNodeMapRange"); fall.inputs[1].default_value = 0.15; fall.inputs[2].default_value = 0.95
    fall.inputs[3].default_value = 1; fall.inputs[4].default_value = 0; L(ln.outputs["Value"], fall.inputs[0])
    L(tc.outputs["Object"], nz.inputs["Vector"])
    thr = nt.nodes.new("ShaderNodeMapRange"); thr.inputs[1].default_value = 0.45; thr.inputs[2].default_value = 0.75
    L(nz.outputs["Fac"], thr.inputs[0])
    mul = nt.nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'; L(thr.outputs[0], mul.inputs[0]); L(fall.outputs[0], mul.inputs[1])
    dens = nt.nodes.new("ShaderNodeMath"); dens.operation = 'MULTIPLY'; dens.inputs[1].default_value = density
    L(mul.outputs[0], dens.inputs[0]); L(dens.outputs[0], vol.inputs["Density"]); L(vol.outputs[0], out.inputs["Volume"])
    return m, dens


def puff(name, loc, r0=0.3, r1=2.5, f0=1, dur=40, color=(0.55, 0.52, 0.48), density=3.0, drift=(0, 0, 0.6)):
    """Клуб пыли/дыма (удар, падение, заливка, землетрясение). Объёмные тени выключены — иначе резкая диагональ на дыме."""
    sc = bpy.context.scene
    if hasattr(sc.eevee, "use_volumetric_shadows"): sc.eevee.use_volumetric_shadows = False
    m, dens = smoke_mat(name + "_m", color, density)
    bm = bmesh.new(); bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=12, radius=1.0)
    o = _obj(name, bm, m); o.location = loc
    o.scale = (0.001,) * 3; o.keyframe_insert("scale", frame=max(1, f0 - 1))
    o.scale = (r0,) * 3; o.keyframe_insert("scale", frame=f0)
    o.scale = (r1,) * 3; o.keyframe_insert("scale", frame=f0 + dur)
    o.keyframe_insert("location", frame=f0)
    o.location = Vector(loc) + Vector(drift); o.keyframe_insert("location", frame=f0 + dur)
    for f, v in ((f0, density), (f0 + dur, 0.0)):
        dens.inputs[1].default_value = v; dens.inputs[1].keyframe_insert("default_value", frame=f)
    return o


def crane(path, loc=(-13.0, 0.0, 0), yaw=-90.0, boom_keys=("strela", "boom", "jib", "koleno", "hook", "kryuk", "tros"),
          pivot=(0, -5.9, 3.25), boom_deg=25.0, ext=1.0):
    """Автокран из модели (Sketchfab, CC BY): части стрелы (по именам boom_keys) вешаются на пивот — стрела поднимается
    (rotation_euler.x) и выдвигается (scale.y). pivot — пятка стрелы в координатах модели: подбери по габариту модели.
    Возвращает (root, пивот стрелы)."""
    root = os_.import_model(path, "CRANE", loc, yaw)
    boom = os_.parts_by_name(root, *boom_keys)
    piv = bpy.data.objects.new("BOOM_PIVOT", None); bpy.context.scene.collection.objects.link(piv)
    piv.parent = root; piv.location = pivot
    for o in boom:
        o.parent = piv; o.matrix_parent_inverse = Matrix.Translation(-Vector(pivot))
    piv.rotation_euler = (math.radians(boom_deg), 0, 0); piv.scale = (1, ext, 1)
    if not boom: print("CRANE: части стрелы не найдены — посмотри имена частей модели (o['src']) и передай boom_keys")
    return root, piv
