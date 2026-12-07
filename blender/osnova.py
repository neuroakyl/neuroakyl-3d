"""Основа 3D-студии NeuroAkyl: мир, солнце, земля, трава, материалы, модели, камера, инфографика, рендер, проверка кадра.

Работает в Blender 4.2+ (проверено на 5.3). Подключается из файла шотов ролика:

    import importlib.util, os
    SK = os.path.expanduser("~/.claude/skills/3d-roliki/blender")
    def mod(n):
        s = importlib.util.spec_from_file_location(n, f"{SK}/{n}.py"); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
    os_ = mod("osnova")

Единицы — метры. Ось «вперёд» модели — +Y, верх — +Z. Кадр — 1080×1920 (вертикаль), 30 к/с, EEVEE, AgX.
Всё анимируется ключами по кадрам («запекается») — рендер детерминированный, любой кусок можно перерендерить.
"""
import bpy, bmesh, math, sys, os, io, json, array, contextlib
from mathutils import Vector, Matrix

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FPS = 30
LIME = (0.62, 1.0, 0.10)        # фирменный акцент инфографики (лайм); поменять под бренд ученика
XRAY_BLUE = (0.25, 0.75, 1.0)


# ---------------- библиотека ассетов ----------------
def lib_dir():
    """Папка ассетов (модели, HDRI): переменная LIB3D → local.json навыка {"lib": "..."} → ~/Projects/3d-библиотека."""
    p = os.environ.get("LIB3D")
    if not p:
        lj = os.path.join(ROOT, "local.json")
        if os.path.exists(lj):
            try: p = json.load(open(lj, encoding="utf-8")).get("lib")
            except Exception: p = None
    p = os.path.expanduser(p or "~/Projects/3d-библиотека")
    os.makedirs(p, exist_ok=True)
    return p


LIB = lib_dir()


def asset(rel):
    """Полный путь к ассету в библиотеке. Нет файла — понятная ошибка с подсказкой, как скачать."""
    p = rel if os.path.isabs(rel) else os.path.join(LIB, rel)
    if not os.path.exists(p):
        raise FileNotFoundError(f"нет ассета {p}\n  HDRI/текстура: python инструменты/assets.py hdri <имя>\n"
                                f"  модель: python инструменты/assets.py sketchfab-get <UID> <папка>")
    return p


def find_hdri(prefer=("kloofendal_48d_partly_cloudy_puresky", "", )):
    """Первый подходящий HDRI в LIB/hdri (сначала из prefer)."""
    d = os.path.join(LIB, "hdri")
    files = sorted(f for f in os.listdir(d) if f.lower().endswith((".hdr", ".exr"))) if os.path.isdir(d) else []
    for want in prefer:
        for f in files:
            if want in f: return os.path.join(d, f)
    raise FileNotFoundError("в библиотеке нет HDRI: python инструменты/assets.py hdri kloofendal_48d_partly_cloudy_puresky")


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def reset():
    quiet(bpy.ops.wm.read_homefile, use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = FPS
    sc.unit_settings.system = 'METRIC'
    return sc


# ---------------- небо и солнце ----------------
def build_world(sc, hdri, rot_deg=0.0, strength=1.0):
    w = bpy.data.worlds.new("World"); sc.world = w; w.use_nodes = True
    nt = w.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground"); bg.inputs[1].default_value = strength
    env = nt.nodes.new("ShaderNodeTexEnvironment"); env.image = bpy.data.images.load(hdri, check_existing=True)
    mp = nt.nodes.new("ShaderNodeMapping"); mp.inputs["Rotation"].default_value[2] = math.radians(rot_deg)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    nt.links.new(tc.outputs["Generated"], mp.inputs[0]); nt.links.new(mp.outputs[0], env.inputs[0])
    nt.links.new(env.outputs[0], bg.inputs[0]); nt.links.new(bg.outputs[0], out.inputs[0])
    return w


def hdri_sun_dir(hdri, rot_deg=0.0):
    """Направление на солнце в HDRI (самый яркий пиксель) — лампа-солнце совпадает с небом, тени «правильные»."""
    img = bpy.data.images.load(hdri, check_existing=True)
    W, H = img.size
    px = array.array('f', [0.0]) * (W * H * 4)
    img.pixels.foreach_get(px)
    best, bi = -1, 0
    for i in range(0, W * H, 7):
        l = px[i * 4] + px[i * 4 + 1] + px[i * 4 + 2]
        if l > best: best, bi = l, i
    u = (bi % W) / W; v = (bi // W) / H
    az = -(u - 0.5) * 2 * math.pi - math.radians(rot_deg)
    el = (v - 0.5) * math.pi
    return az, el


def sun_dir(sun, az, el):
    v = Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)))
    sun.rotation_euler = (-v).to_track_quat('-Z', 'Y').to_euler()


def build_sun(az, el, energy=4.5, color=(1.0, 0.93, 0.82)):
    d = bpy.data.lights.new("sun", 'SUN'); d.energy = energy; d.angle = math.radians(1.2); d.color = color
    o = bpy.data.objects.new("sun", d); bpy.context.scene.collection.objects.link(o)
    sun_dir(o, az, el)
    return o


def sun_sweep(sun, az, N, d_az, el0, el1):
    """Тени бегут (таймлапс): солнце поворачивается на d_az° и опускается el0→el1 за шот."""
    for f in range(1, N + 1):
        u = (f - 1) / max(1, N - 1)
        sun_dir(sun, az + math.radians(d_az * u), math.radians(el0 + (el1 - el0) * u))
        sun.keyframe_insert("rotation_euler", frame=f)
    linear(sun)


def golden_hour(sc, sun, az, world=0.55, tint=(1.0, 0.8, 0.62), sun_energy=3.0, sun_color=(1.0, 0.62, 0.35), el=8.0):
    """Закат: лёгкий тинт неба + тёплое низкое солнце. (Умножать мир на сильный цвет нельзя — грязно-коричневый.)"""
    nt = sc.world.node_tree
    bg = [n for n in nt.nodes if n.type == 'BACKGROUND'][0]; env = [n for n in nt.nodes if n.type == 'TEX_ENVIRONMENT'][0]
    bg.inputs[1].default_value = world
    mx = nt.nodes.new("ShaderNodeMix"); mx.data_type = 'RGBA'; mx.blend_type = 'MULTIPLY'; mx.inputs["Factor"].default_value = 1.0
    mx.inputs["B"].default_value = (*tint, 1)
    nt.links.new(env.outputs[0], mx.inputs["A"]); nt.links.new(mx.outputs["Result"], bg.inputs[0])
    sun.data.energy = sun_energy; sun.data.color = sun_color
    sun_dir(sun, az, math.radians(el))


def dark_studio(sc, key=(6, 2, 7), target=(0, 0, 1.5), energy=900):
    """Тёмная студия для рентгена и инфографики: градиент сине-чёрный, один мягкий ключевой свет. Земля и солнце прячутся."""
    w = sc.world; nt = w.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld"); bg = nt.nodes.new("ShaderNodeBackground")
    tc = nt.nodes.new("ShaderNodeTexCoord"); sep = nt.nodes.new("ShaderNodeSeparateXYZ"); ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.002, 0.004, 0.01, 1); ramp.color_ramp.elements[1].color = (0.01, 0.03, 0.06, 1)
    mr = nt.nodes.new("ShaderNodeMapRange"); mr.inputs[1].default_value = -0.2; mr.inputs[2].default_value = 0.6
    nt.links.new(tc.outputs["Generated"], sep.inputs[0]); nt.links.new(sep.outputs[2], mr.inputs[0])
    nt.links.new(mr.outputs[0], ramp.inputs[0]); nt.links.new(ramp.outputs[0], bg.inputs[0]); nt.links.new(bg.outputs[0], out.inputs[0])
    for o in list(bpy.data.objects):
        if o.name.startswith(("ground", "sun")): o.hide_render = True
    ld = bpy.data.lights.new("studio_key", 'AREA'); ld.energy = energy; ld.size = 6; ld.color = (0.75, 0.85, 1.0)
    lo = bpy.data.objects.new("studio_key", ld); bpy.context.scene.collection.objects.link(lo)
    look(lo, key, target)
    return lo


# ---------------- земля и трава ----------------
def build_ground(size=400.0, flat=24.0, pad=(13.0, 14.5), pad_color=((0.10, 0.075, 0.05), (0.20, 0.155, 0.11))):
    """Ровная площадка ±flat м (стройка), дальше пологие холмы. Пятно грунта ±pad вокруг центра, трава вокруг.
    pad=None — земля вся травяная."""
    me = bpy.data.meshes.new("ground"); bm = bmesh.new()
    xs = sorted(set([round(-size / 2 + i * 4.0, 2) for i in range(int(size / 4) + 1)] + [round(-30 + i * 0.5, 2) for i in range(121)]))
    def hz(x, y):
        r = max(0.0, max(abs(x), abs(y)) - flat)
        return (min(1.0, r / 40.0) ** 2) * (2.5 * math.sin(x * 0.03 + 1.2) * math.sin(y * 0.025) + 1.5 * math.sin(x * 0.07 + y * 0.05))
    vs = [[bm.verts.new((x, y, hz(x, y))) for x in xs] for y in xs]
    for j in range(len(xs) - 1):
        for i in range(len(xs) - 1):
            bm.faces.new((vs[j][i], vs[j][i + 1], vs[j + 1][i + 1], vs[j + 1][i]))
    bm.to_mesh(me); bm.free()
    for p in me.polygons: p.use_smooth = True
    o = bpy.data.objects.new("ground", me); bpy.context.scene.collection.objects.link(o)
    m = bpy.data.materials.new("ground_mat"); m.use_nodes = True; nt = m.node_tree; L = nt.links.new
    b = nt.nodes["Principled BSDF"]; b.inputs["Roughness"].default_value = 0.95; b.inputs["Specular IOR Level"].default_value = 0.12
    tc = nt.nodes.new("ShaderNodeTexCoord")
    fine = nt.nodes.new("ShaderNodeTexNoise"); fine.inputs["Scale"].default_value = 3.0; fine.inputs["Detail"].default_value = 10
    L(tc.outputs["Object"], fine.inputs["Vector"])
    grass = nt.nodes.new("ShaderNodeValToRGB")
    grass.color_ramp.elements[0].color = (0.025, 0.04, 0.01, 1); grass.color_ramp.elements[1].color = (0.06, 0.075, 0.025, 1)
    L(fine.outputs["Fac"], grass.inputs[0])
    if pad:
        sep = nt.nodes.new("ShaderNodeSeparateXYZ"); L(tc.outputs["Object"], sep.inputs[0])
        ax = nt.nodes.new("ShaderNodeMath"); ax.operation = 'ABSOLUTE'; L(sep.outputs[0], ax.inputs[0])
        ay = nt.nodes.new("ShaderNodeMath"); ay.operation = 'ABSOLUTE'; L(sep.outputs[1], ay.inputs[0])
        sx = nt.nodes.new("ShaderNodeMath"); sx.operation = 'MULTIPLY'; sx.inputs[1].default_value = pad[1] / pad[0] * 0.82
        L(ax.outputs[0], sx.inputs[0])
        mxm = nt.nodes.new("ShaderNodeMath"); mxm.operation = 'MAXIMUM'; L(sx.outputs[0], mxm.inputs[0]); L(ay.outputs[0], mxm.inputs[1])
        nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 0.35; L(tc.outputs["Object"], nz.inputs["Vector"])
        edge = nt.nodes.new("ShaderNodeMath"); edge.operation = 'MULTIPLY_ADD'; edge.inputs[1].default_value = 2.5
        L(nz.outputs["Fac"], edge.inputs[0]); L(mxm.outputs[0], edge.inputs[2])
        pm = nt.nodes.new("ShaderNodeMapRange"); pm.inputs[1].default_value = pad[0]; pm.inputs[2].default_value = pad[1]
        pm.inputs[3].default_value = 1.0; pm.inputs[4].default_value = 0.0; L(edge.outputs[0], pm.inputs[0])
        dirt = nt.nodes.new("ShaderNodeValToRGB")
        dirt.color_ramp.elements[0].color = (*pad_color[0], 1); dirt.color_ramp.elements[1].color = (*pad_color[1], 1)
        L(fine.outputs["Fac"], dirt.inputs[0])
        mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = 'RGBA'
        L(pm.outputs[0], mix.inputs["Factor"]); L(grass.outputs[0], mix.inputs["A"]); L(dirt.outputs[0], mix.inputs["B"])
        L(mix.outputs["Result"], b.inputs["Base Color"])
    else:
        L(grass.outputs[0], b.inputs["Base Color"])
    bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.5
    L(fine.outputs["Fac"], bump.inputs["Height"]); L(bump.outputs[0], b.inputs["Normal"])
    o.data.materials.append(m)
    return o


def make_blade():
    me = bpy.data.meshes.new("blade"); bm = bmesh.new()
    pts = []
    for i in range(5):
        t = i / 4; w = 0.02 * (1 - t) + 0.0015
        bend = 0.06 * t * t
        pts.append((bm.verts.new((-w, bend, t)), bm.verts.new((w, bend, t))))
    for (a, b), (c, d) in zip(pts, pts[1:]): bm.faces.new((a, b, d, c))
    uv = bm.loops.layers.uv.new()
    for f in bm.faces:
        for l in f.loops: l[uv].uv = (0.5, l.vert.co.z)
    bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new("BLADE", me); bpy.context.scene.collection.objects.link(o)
    o.hide_render = True; o.hide_viewport = True
    m = bpy.data.materials.new("grass_mat"); m.use_nodes = True; nt = m.node_tree
    b = nt.nodes["Principled BSDF"]; b.inputs["Roughness"].default_value = 0.55
    b.inputs["Specular IOR Level"].default_value = 0.3
    b.inputs["Transmission Weight"].default_value = 0.15
    uvn = nt.nodes.new("ShaderNodeUVMap"); sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.012, 0.025, 0.006, 1)
    ramp.color_ramp.elements[1].color = (0.11, 0.14, 0.03, 1)
    ramp.color_ramp.elements.new(0.75).color = (0.07, 0.11, 0.02, 1)
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = 'RGBA'; mix.blend_type = 'MULTIPLY'
    hue = nt.nodes.new("ShaderNodeValToRGB")
    hue.color_ramp.elements[0].color = (0.8, 0.9, 0.6, 1); hue.color_ramp.elements[1].color = (1.4, 1.2, 0.8, 1)
    nt.links.new(uvn.outputs[0], sep.inputs[0]); nt.links.new(sep.outputs[1], ramp.inputs[0])
    nt.links.new(oi.outputs["Random"], hue.inputs[0])
    nt.links.new(ramp.outputs[0], mix.inputs["A"]); nt.links.new(hue.outputs[0], mix.inputs["B"])
    mix.inputs["Factor"].default_value = 1.0
    nt.links.new(mix.outputs["Result"], b.inputs["Base Color"])
    me.materials.append(m)
    return o


def add_grass(ground, rect=(-40, 40, -40, 40), pad=(18.0, 15.0), density=260, height=(0.18, 0.45)):
    """Трава только в прямоугольнике rect=(x0,x1,y0,y1) — то, что видит камера шота, — кроме пятна стройки |x|<pad0, |y|<pad1.
    Трава — главный тормоз рендера: прямоугольник не больше ~60×60 м вокруг камеры, дальше хватит цвета земли."""
    blade = make_blade()
    ng = bpy.data.node_groups.new("grass", 'GeometryNodeTree')
    ng.interface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    ng.interface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N = ng.nodes; Lk = ng.links.new
    gi = N.new("NodeGroupInput"); go = N.new("NodeGroupOutput")
    pos = N.new("GeometryNodeInputPosition"); sep = N.new("ShaderNodeSeparateXYZ"); Lk(pos.outputs[0], sep.inputs[0])
    def cmp(sock, op, val):
        c = N.new("FunctionNodeCompare"); c.data_type = 'FLOAT'; c.operation = op
        Lk(sock, c.inputs[0]); c.inputs[1].default_value = val; return c.outputs[0]
    def band(a, b, op='AND'):
        n = N.new("FunctionNodeBooleanMath"); n.operation = op; Lk(a, n.inputs[0]); Lk(b, n.inputs[1]); return n.outputs[0]
    ax = N.new("ShaderNodeMath"); ax.operation = 'ABSOLUTE'; Lk(sep.outputs[0], ax.inputs[0])
    ay = N.new("ShaderNodeMath"); ay.operation = 'ABSOLUTE'; Lk(sep.outputs[1], ay.inputs[0])
    inr = band(band(cmp(sep.outputs[0], 'GREATER_THAN', rect[0]), cmp(sep.outputs[0], 'LESS_THAN', rect[1])),
               band(cmp(sep.outputs[1], 'GREATER_THAN', rect[2]), cmp(sep.outputs[1], 'LESS_THAN', rect[3])))
    sel = band(band(cmp(ax.outputs[0], 'GREATER_THAN', pad[0]), cmp(ay.outputs[0], 'GREATER_THAN', pad[1]), 'OR'), inr) if pad else inr
    dist = N.new("GeometryNodeDistributePointsOnFaces"); dist.distribute_method = 'RANDOM'
    dist.inputs["Density"].default_value = density
    Lk(gi.outputs[0], dist.inputs["Mesh"]); Lk(sel, dist.inputs["Selection"])
    info = N.new("GeometryNodeObjectInfo"); info.inputs["Object"].default_value = blade
    inst = N.new("GeometryNodeInstanceOnPoints")
    rr = N.new("FunctionNodeRandomValue"); rr.data_type = 'FLOAT_VECTOR'
    rr.inputs["Min"].default_value = (-0.25, -0.25, 0); rr.inputs["Max"].default_value = (0.25, 0.25, 6.283)
    rs = N.new("FunctionNodeRandomValue"); rs.data_type = 'FLOAT'
    [x for x in rs.inputs if x.name == "Min" and x.type == 'VALUE'][0].default_value = height[0]
    [x for x in rs.inputs if x.name == "Max" and x.type == 'VALUE'][0].default_value = height[1]
    Lk(dist.outputs["Points"], inst.inputs["Points"]); Lk(info.outputs["Geometry"], inst.inputs["Instance"])
    Lk(rr.outputs[0], inst.inputs["Rotation"]); Lk([x for x in rs.outputs if x.type == 'VALUE'][0], inst.inputs["Scale"])
    join = N.new("GeometryNodeJoinGeometry")
    Lk(gi.outputs[0], join.inputs[0]); Lk(inst.outputs[0], join.inputs[0]); Lk(join.outputs[0], go.inputs[0])
    md = ground.modifiers.new("grass", 'NODES'); md.node_group = ng
    return md


# ---------------- материалы ----------------
def pbr(name, color, rough=0.5, metal=0.0, emit=None, es=0.0, alpha=None):
    """Простой материал. Возвращает (материал, узел BSDF) — по узлу можно ставить ключи свечения."""
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1); b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1); b.inputs["Emission Strength"].default_value = es
    if alpha is not None:
        b.inputs["Alpha"].default_value = alpha
        if hasattr(m, "surface_render_method"): m.surface_render_method = 'BLENDED'
    return m, b


def emit_mat(name, color=LIME, strength=4.0):
    """Чистое свечение (линии инфографики, пунктир, метки). Сила 3–5 на дневном свету (больше — цвет выгорает в белый),
    до 8 в тёмной студии. Возвращает (материал, узел Emission)."""
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial"); em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (*color, 1); em.inputs["Strength"].default_value = strength
    nt.links.new(em.outputs[0], out.inputs[0])
    return m, em


def concrete_mat(name="concrete", base=(0.24, 0.23, 0.215), wet=False):
    """Бетон с шумом и лёгким рельефом. wet=True — читает атрибут «wet» (свежий тёмный бетон у сопла 3D-принтера)."""
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; L = nt.links.new
    b = nt.nodes["Principled BSDF"]; b.inputs["Roughness"].default_value = 0.95
    b.inputs["Specular IOR Level"].default_value = 0.08
    tc = nt.nodes.new("ShaderNodeTexCoord")
    nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 18; nz.inputs["Detail"].default_value = 8
    L(tc.outputs["Object"], nz.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (base[0] * 0.8, base[1] * 0.8, base[2] * 0.8, 1)
    ramp.color_ramp.elements[1].color = (base[0] * 1.15, base[1] * 1.15, base[2] * 1.12, 1)
    L(nz.outputs["Fac"], ramp.inputs[0])
    bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.25
    L(nz.outputs["Fac"], bump.inputs["Height"]); L(bump.outputs[0], b.inputs["Normal"])
    if wet:
        at = nt.nodes.new("ShaderNodeAttribute"); at.attribute_name = "wet"; at.attribute_type = 'GEOMETRY'
        mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = 'RGBA'
        mix.inputs["B"].default_value = (base[0] * 0.28, base[1] * 0.27, base[2] * 0.26, 1)
        L(at.outputs["Fac"], mix.inputs["Factor"]); L(ramp.outputs[0], mix.inputs["A"])
        L(mix.outputs["Result"], b.inputs["Base Color"])
        rmix = nt.nodes.new("ShaderNodeMapRange"); rmix.inputs[3].default_value = 0.95; rmix.inputs[4].default_value = 0.4
        L(at.outputs["Fac"], rmix.inputs[0]); L(rmix.outputs[0], b.inputs["Roughness"])
    else:
        L(ramp.outputs[0], b.inputs["Base Color"])
    return m


def xray_mat(name="xray", color=XRAY_BLUE, strength=1.5):
    """Рентген: светятся только края (Layer Weight), середина прозрачная. Главную деталь внутри — тем же материалом лаймом
    (color=LIME, strength=3) — она «горит» сквозь корпус. Возвращает (материал, узел Emission)."""
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; nt.nodes.clear(); L = nt.links.new
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    lw = nt.nodes.new("ShaderNodeLayerWeight"); lw.inputs["Blend"].default_value = 0.2
    pw = nt.nodes.new("ShaderNodeMath"); pw.operation = 'POWER'; pw.inputs[1].default_value = 2.6
    em = nt.nodes.new("ShaderNodeEmission"); em.inputs["Color"].default_value = (*color, 1); em.inputs["Strength"].default_value = strength
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    mx = nt.nodes.new("ShaderNodeMixShader")
    flo = nt.nodes.new("ShaderNodeMath"); flo.operation = 'MAXIMUM'; flo.inputs[1].default_value = 0.015
    L(lw.outputs["Facing"], pw.inputs[0]); L(pw.outputs[0], flo.inputs[0]); L(flo.outputs[0], mx.inputs[0])
    L(tr.outputs[0], mx.inputs[1]); L(em.outputs[0], mx.inputs[2]); L(mx.outputs[0], out.inputs[0])
    if hasattr(m, "surface_render_method"): m.surface_render_method = 'BLENDED'
    if hasattr(m, "use_backface_culling"): m.use_backface_culling = False
    return m, em


def apply_mat(objs, m):
    """Заменить материалы у мешей (и у их детей)."""
    stack = list(objs)
    while stack:
        o = stack.pop(); stack += list(o.children)
        if o.type not in ('MESH', 'CURVE'): continue
        if not o.material_slots: o.data.materials.append(m)
        for s in o.material_slots: s.material = m


def key_value(sock, frame, v):
    sock.default_value = v; sock.keyframe_insert("default_value", frame=frame)


def pulse(sock, pairs):
    """Ключи свечения/значения: pulse(bsdf.inputs["Emission Strength"], [(1, 0), (20, 6), (40, 2)])."""
    for f, v in pairs: key_value(sock, f, v)


# ---------------- модели ----------------
def import_model(path, name, loc=(0, 0, 0), yaw=0.0, scale=1.0, lift=None, fit=None):
    """Импорт glTF/GLB/FBX/OBJ. Все меши запекаются в мир и вешаются на пустышку name; низ модели ставится на z=loc.z.
    fit=метры — подогнать наибольший размер модели (у моделей из интернета масштаб бывает любой: проверяй!).
    Возвращает пустышку-корень. У мешей в o["src"] — исходное имя (по нему режут модель на части: стрела, двери…)."""
    path = asset(path)
    before = set(bpy.data.objects)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".gltf", ".glb"): quiet(bpy.ops.import_scene.gltf, filepath=path)
    elif ext == ".fbx": quiet(bpy.ops.import_scene.fbx, filepath=path)
    elif ext == ".obj": quiet(bpy.ops.wm.obj_import, filepath=path)
    else: raise ValueError("формат не поддержан: " + ext)
    new = [o for o in bpy.data.objects if o not in before]
    bpy.context.view_layer.update()
    root = bpy.data.objects.new(name, None); bpy.context.scene.collection.objects.link(root)
    meshes = [o for o in new if o.type == 'MESH']
    pts = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    if fit:
        size = max(max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3))
        scale = scale * fit / max(size, 1e-6)
    cx = (max(p.x for p in pts) + min(p.x for p in pts)) / 2 * scale
    cy = (max(p.y for p in pts) + min(p.y for p in pts)) / 2 * scale
    zmin = min(p.z for p in pts) * scale
    for o in meshes:
        o["src"] = (o.parent.name if o.parent else o.name)
        mw = o.matrix_world.copy(); o.parent = None
        if o.data.users > 1: o.data = o.data.copy()
        o.data.transform(Matrix.Translation((-cx, -cy, 0)) @ Matrix.Scale(scale, 4) @ mw); o.matrix_world = Matrix.Identity(4)
        o.parent = root
    for o in new:
        if o.type != 'MESH': bpy.data.objects.remove(o)
    root.location = (loc[0], loc[1], loc[2] - (zmin if lift is None else lift))
    root.rotation_euler = (0, 0, math.radians(yaw))
    root["size"] = [round((max(p[i] for p in pts) - min(p[i] for p in pts)) * scale, 2) for i in range(3)]
    print(f"MODEL {name}: габарит x/y/z = {root['size']} м (проверь с реальным размером!)")
    return root


def parts_by_name(root, *keys):
    """Части модели, у которых в исходном имени есть любое из keys (без регистра)."""
    keys = [k.lower() for k in keys]
    return [o for o in root.children if any(k in o.get("src", o.name).lower() for k in keys)]


def _obj(name, bm, mat, parent=None):
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o)
    if mat: o.data.materials.append(mat)
    if parent: o.parent = parent
    return o


def _box(bm, c, s):
    g = bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=s, verts=g["verts"]); bmesh.ops.translate(bm, vec=c, verts=g["verts"])
    return g


def _cyl_between(bm, a, b, r, seg=8):
    a, b = Vector(a), Vector(b); d = b - a; L = d.length
    if L < 1e-4: return
    geom = bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r, radius2=r, depth=L)
    rot = d.normalized().to_track_quat('Z', 'Y').to_matrix().to_4x4()
    bmesh.ops.transform(bm, matrix=Matrix.Translation((a + b) / 2) @ rot, verts=geom["verts"])


def box(name, center, size, mat=None, bevel=0.0, parent=None):
    bm = bmesh.new(); _box(bm, center, size)
    o = _obj(name, bm, mat, parent)
    if bevel:
        bv = o.modifiers.new("bevel", 'BEVEL'); bv.width = bevel; bv.segments = 2
    return o


# ---------------- камера ----------------
def ease(x):
    x = max(0.0, min(1.0, x)); return x * x * (3 - 2 * x)


def ease_out(x):
    x = max(0.0, min(1.0, x)); return 1 - (1 - x) ** 3


def lerp(a, b, t): return Vector(a).lerp(Vector(b), t)


def look(obj, loc, target):
    obj.location = Vector(loc)
    obj.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()


def new_cam(lens=24, fstop=None, focus_dist=None, focus_obj=None):
    """lens 18–24 — общий план (наш основной), 28–35 — средний, 50+ — крупный (только главная деталь)."""
    d = bpy.data.cameras.new("CAM"); d.lens = lens; d.sensor_width = 36
    if fstop:
        d.dof.use_dof = True; d.dof.aperture_fstop = fstop
        if focus_dist: d.dof.focus_distance = focus_dist
        if focus_obj: d.dof.focus_object = focus_obj
    o = bpy.data.objects.new("CAM", d); bpy.context.scene.collection.objects.link(o)
    bpy.context.scene.camera = o
    return o


PAN_MAX = 3.0      # градусов поворота камеры за кадр: больше — кадр смазывается в кашу (правка автора, ролик 109)


def bake_cam(cam, N, pos_fn, tgt_fn, shake=None):
    """Камера по функциям pos_fn(u), tgt_fn(u), u=0..1 — ключ на каждый кадр (плавно, без рывков).
    Углы держим непрерывными: одна и та же ориентация записывается разными тройками углов, и to_euler() может
    перескочить с одной на другую (120°,0°,150° → 300°,−180°,−30°). Между кадрами размытие движения проходит через полный
    кувырок — весь кадр в кашу на 1–2 кадра (ролик 109, 26-я секунда).
    Печатает PAN: наибольший поворот за кадр; больше PAN_MAX — ⚠, шот переделать (камеру отнести от трассы предмета)."""
    prev_e = None; prev_d = None; worst = (0.0, 1)
    for f in range(1, N + 1):
        u = (f - 1) / max(1, N - 1)
        p = Vector(pos_fn(u)); t = Vector(tgt_fn(u))
        if shake: p = p + shake(f); t = t + shake(f) * 0.6
        cam.location = p
        q = (t - p).to_track_quat('-Z', 'Y')
        e = q.to_euler('XYZ', prev_e) if prev_e is not None else q.to_euler('XYZ')   # ближайшая запись углов к прошлому кадру
        cam.rotation_euler = e; prev_e = e.copy()
        d = (t - p).normalized()
        if prev_d is not None:
            a = math.degrees(prev_d.angle(d, 0.0))
            if a > worst[0]: worst = (a, f)
        prev_d = d
        cam.keyframe_insert("location", frame=f); cam.keyframe_insert("rotation_euler", frame=f)
    linear(cam)
    print(f"PAN {cam.name}: до {worst[0]:.1f}°/кадр (кадр {worst[1]})"
          + (f"  ⚠ РЫВОК КАМЕРЫ: больше {PAN_MAX}°/кадр — смаз, предмет вылетит из кадра. Отнеси камеру от трассы или замедли" if worst[0] > PAN_MAX else "  ок"))


def orbit(center, r, a0, a1, z0, z1):
    """Облёт: угол a0→a1 (градусы) на радиусе r, высота z0→z1. Медленно: 15–25° за 3 с — дорого; 90° за 3 с — дёшево и дёргано."""
    c = Vector(center)
    def f(u):
        a = math.radians(a0 + (a1 - a0) * u)
        return (c.x + r * math.cos(a), c.y + r * math.sin(a), z0 + (z1 - z0) * u)
    return f


def handheld(amp=0.03, seed=1):
    """Лёгкая «ручная» тряска (для живости дрона/оператора), амплитуда в метрах."""
    from mathutils import noise
    return lambda f: Vector((noise.noise(Vector((f * 0.03, seed, 0))), noise.noise(Vector((seed, f * 0.03, 0))),
                             noise.noise(Vector((0, seed, f * 0.03))))) * amp


def _fcurves(action):
    if hasattr(action, "fcurves"):
        try: return list(action.fcurves)
        except Exception: pass
    out = []
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for cb in strip.channelbags: out += list(cb.fcurves)
    return out


def linear(o):
    for ad in (getattr(o, "animation_data", None),):
        if ad and ad.action:
            for fc in _fcurves(ad.action):
                for k in fc.keyframe_points: k.interpolation = 'LINEAR'


def euler_bez_skachkov(sc, porog=60.0):
    """Страховка перед рендером: у камер и объектов без родителя ищет скачок записи углов между соседними кадрами
    (сам поворот маленький, а тройка углов прыгнула — см. bake_cam) и переписывает ключи на ближайшую запись.
    Колёса и винты (дети, быстро крутятся по делу) не трогает. Возвращает число исправленных скачков."""
    from mathutils import Euler
    total = 0
    for ob in sc.objects:
        ad = getattr(ob, "animation_data", None)
        if not (ad and ad.action) or ob.rotation_mode != 'XYZ': continue
        if ob.type != 'CAMERA' and ob.parent is not None: continue
        fcs = sorted([fc for fc in _fcurves(ad.action) if fc.data_path == "rotation_euler"], key=lambda fc: fc.array_index)
        if len(fcs) != 3: continue
        frames = sorted({int(round(k.co.x)) for fc in fcs for k in fc.keyframe_points})
        prev = None; bad = []
        new = {}
        for f in frames:
            e = Euler([fc.evaluate(f) for fc in fcs], 'XYZ')
            if prev is not None:
                turn = math.degrees(prev.to_quaternion().rotation_difference(e.to_quaternion()).angle)
                jump = max(abs(math.degrees(a - b)) for a, b in zip(e, prev))
                if jump > porog and turn < porog / 2:
                    bad.append(f)
                e = e.to_quaternion().to_euler('XYZ', prev)
            new[f] = e; prev = e
        if bad:
            for i, fc in enumerate(fcs):
                for k in fc.keyframe_points:
                    f = int(round(k.co.x))
                    if f in new:
                        d = new[f][i] - k.co.y
                        k.co.y += d; k.handle_left.y += d; k.handle_right.y += d
                fc.update()
            total += len(bad)
            print(f"EULER {ob.name}: скачок записи углов на кадрах {bad[:6]} — исправлено (иначе размытие движения дало бы кашу)")
    return total


def keyed(o, attr, pairs, interp=None):
    """keyed(obj, "location", [(1, (0,0,3)), (30, (0,0,0))]) — ключи по кадрам."""
    for f, v in pairs:
        setattr(o, attr, v); o.keyframe_insert(attr, frame=f)
    if interp == 'LINEAR': linear(o)


def show_from(o, f_show, f_hide=None):
    """Объект появляется в кадре f_show (и пропадает в f_hide)."""
    o.hide_render = True; o.keyframe_insert("hide_render", frame=1)
    o.hide_render = False; o.keyframe_insert("hide_render", frame=f_show)
    if f_hide:
        o.hide_render = True; o.keyframe_insert("hide_render", frame=f_hide)


# ---------------- инфографика в 3D ----------------
def dim_line(name, a, b, f0=1, dur=20, color=LIME, r=0.035, tick=0.35, strength=3.5):
    """Размерная линия a→b (метры), растёт от середины к краям за dur кадров с f0; на концах засечки.
    Свечение 3–5: сильнее — AgX выжигает лайм в белый. Толщина r: общий план с 20–30 м — 0.08–0.1.
    Подпись (например «12 м») ставит монтаж по якорю name — см. anchor()/export_anchors()."""
    a, b = Vector(a), Vector(b); mid = (a + b) / 2; d = b - a; L = d.length
    m, em = emit_mat(name + "_mat", color, strength)
    # корень в середине, локальная Z смотрит вдоль линии, локальная X — засечки
    root = bpy.data.objects.new(name, None); bpy.context.scene.collection.objects.link(root)
    root.location = mid; root.rotation_mode = 'QUATERNION'
    up = Vector((0, 0, 1)) if abs(d.normalized().z) < 0.9 else Vector((1, 0, 0))
    root.rotation_quaternion = d.normalized().to_track_quat('Z', 'Y' if up.z else 'X')
    bm = bmesh.new(); _cyl_between(bm, (0, 0, -L / 2), (0, 0, L / 2), r, 10)
    line = _obj(name + "_line", bm, m, root)
    ticks = []
    for sgn in (-1, 1):
        bm = bmesh.new(); _cyl_between(bm, (0, -tick / 2, 0), (0, tick / 2, 0), r, 10)
        ticks.append((_obj(name + "_tick", bm, m, root), sgn))
    for f in sorted({1, max(1, f0 - 1)}):
        line.scale = (1, 1, 0.001); line.keyframe_insert("scale", frame=f)
        for t, sgn in ticks:
            t.location = (0, 0, 0); t.scale = (0.001,) * 3
            t.keyframe_insert("location", frame=f); t.keyframe_insert("scale", frame=f)
    for f in range(f0, f0 + dur + 1):
        s = max(0.001, ease_out((f - f0) / max(1, dur)))
        line.scale = (1, 1, s); line.keyframe_insert("scale", frame=f)
        for t, sgn in ticks:
            t.location = (0, 0, sgn * L / 2 * s); t.keyframe_insert("location", frame=f)
            t.scale = (1, 1, 1); t.keyframe_insert("scale", frame=f)
    anchor(name, mid)
    return root, em


def dashed(name, a, b, dash=0.4, gap=0.3, r=0.02, color=LIME, strength=4.0):
    """Пунктир a→b (ориентир, траектория, «отсюда — туда»)."""
    a, b = Vector(a), Vector(b); d = b - a; L = d.length; z = d.normalized()
    m, em = emit_mat(name + "_mat", color, strength)
    bm = bmesh.new(); s = 0.0
    while s < L:
        e = min(L, s + dash); _cyl_between(bm, a + z * s, a + z * e, r, 8); s = e + gap
    return _obj(name, bm, m), em


def ring_marker(name, loc, radius=1.0, color=LIME, f0=1, dur=12, strength=4.0, normal=(0, 0, 1)):
    """Кольцо-метка на земле/детали: раскрывается за dur кадров (точка внимания)."""
    m, em = emit_mat(name + "_mat", color, strength)
    cu = bpy.data.curves.new(name, 'CURVE'); cu.dimensions = '3D'; cu.bevel_depth = radius * 0.035; cu.bevel_resolution = 2
    sp = cu.splines.new('POLY'); sp.points.add(63); sp.use_cyclic_u = True
    for i, p in enumerate(sp.points):
        a = 2 * math.pi * i / 64; p.co = (radius * math.cos(a), radius * math.sin(a), 0, 1)
    o = bpy.data.objects.new(name, cu); bpy.context.scene.collection.objects.link(o)
    cu.materials.append(m)
    o.location = loc
    o.rotation_euler = Vector(normal).to_track_quat('Z', 'Y').to_euler()
    keyed(o, "scale", [(1, (0.001,) * 3), (f0, (0.001,) * 3)])
    for f in range(f0, f0 + dur + 1):
        o.scale = (max(0.001, ease_out((f - f0) / dur)),) * 3; o.keyframe_insert("scale", frame=f)
    anchor(name, loc)
    return o, em


def anchor(name, loc, parent=None):
    """Невидимая точка-якорь. Её экранные координаты по кадрам выгружает export_anchors() —
    монтаж (remotion/Vynoska.tsx) рисует к ней выноску: линия + подпись + число, приклеенные к 3D-объекту."""
    o = bpy.data.objects.new("ANCHOR_" + name, None); bpy.context.scene.collection.objects.link(o)
    o.empty_display_size = 0.2
    if parent:
        o.parent = parent; o.location = loc
    else:
        o.location = loc
    return o


def export_anchors(sc, path, N=None):
    """Пиксельные координаты якорей в кадре 1080×1920 по всем кадрам шота → JSON для выносок в монтаже."""
    from bpy_extras.object_utils import world_to_camera_view
    N = N or sc.frame_end
    W, H = sc.render.resolution_x, sc.render.resolution_y
    anchors = [o for o in bpy.data.objects if o.name.startswith("ANCHOR_")]
    data = {"fps": FPS, "w": W, "h": H, "frames": N, "anchors": {o.name[7:]: [] for o in anchors}}
    for f in range(1, N + 1):
        sc.frame_set(f)
        for o in anchors:
            p = world_to_camera_view(sc, sc.camera, o.matrix_world.translation)
            vis = 0.0 <= p.x <= 1.0 and 0.0 <= p.y <= 1.0 and p.z > 0
            data["anchors"][o.name[7:]].append([round(p.x * W, 1), round((1 - p.y) * H, 1), 1 if vis else 0])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(data, open(path, "w", encoding="utf-8"))
    print(f"ANCHORS {len(anchors)} → {path}")


# ---------------- проверка кадра кодом ----------------
def glavnoe(*objs):
    """Пометить главный предмет шота — по нему печатается проверка кадра."""
    for o in objs: o["glavnoe"] = True


def kadr_report(sc, name=""):
    """Печатает, где в кадре главный предмет (доли кадра, y снизу) и предупреждения:
    режется краем, мелкий (< 15 % высоты кадра на общем — норма, на хуке — нет), «вид ребром», уходит под интерфейс Instagram."""
    from bpy_extras.object_utils import world_to_camera_view
    objs = [o for o in bpy.data.objects if o.get("glavnoe")]
    meshes = []
    for o in objs:
        meshes += [c for c in ([o] + list(o.children_recursive)) if c.type == 'MESH' and not c.hide_render]
    if not meshes:
        print(f"KADR {name}: главный предмет не помечен (os.glavnoe(obj))"); return None
    pts = [world_to_camera_view(sc, sc.camera, c.matrix_world @ Vector(v)) for c in meshes for v in c.bound_box]
    xs = [p.x for p in pts]; ys = [p.y for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    warn = []
    if x0 < -0.02 or x1 > 1.02: warn.append("РЕЖЕТСЯ по бокам")
    if y1 > 1.02 or y0 < -0.02: warn.append("РЕЖЕТСЯ сверху/снизу")
    if (y1 - y0) < 0.08: warn.append("ВИД РЕБРОМ или очень далеко")
    elif (y1 - y0) < 0.15: warn.append("мелко (ок только для дальнего плана)")
    if y0 < 0.18 and y1 < 0.35: warn.append("внизу под подписью Instagram")
    print(f"KADR {name} f{sc.frame_current}: x {x0:.2f}..{x1:.2f}  y(снизу) {y0:.2f}..{y1:.2f}  высота {y1 - y0:.2f}"
          + ("  ⚠ " + "; ".join(warn) if warn else "  ок"))
    return dict(x=(x0, x1), y=(y0, y1), warn=warn)


# ---------------- рендер ----------------
def render_setup(sc, w=1080, h_=1920, pct=100, samples=24, motion_blur=True):
    """EEVEE, AgX. 20–24 сэмпла хватает (рентген и стекло тоже). Трассировка лучей EEVEE не нужна — картинка та же, рендер дольше."""
    sc.render.engine = 'BLENDER_EEVEE_NEXT' if 'BLENDER_EEVEE_NEXT' in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items] else 'BLENDER_EEVEE'
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = w, h_, pct
    sc.view_settings.view_transform = 'AgX'
    try: sc.view_settings.look = 'AgX - Medium High Contrast'
    except Exception: pass
    ee = sc.eevee
    for attr, val in (("taa_render_samples", samples), ("use_shadows", True), ("use_raytracing", False)):
        if hasattr(ee, attr): setattr(ee, attr, val)
    sc.render.use_motion_blur = motion_blur
    sc.render.image_settings.file_format = 'PNG'


def build_env(hdri=None, rot=150.0, grass=True, sun_el=None, sun_energy=4.5, ground=True, pad=(13.0, 14.5)):
    """Стандартная сцена на улице: HDRI-небо с горами/облаками, солнце из HDRI, земля, трава в зоне камеры.
    grass: False / True / dict(rect=(x0,x1,y0,y1), pad=(..), density=..). Возвращает (scene, sun, азимут солнца)."""
    sc = reset()
    hdri = hdri or find_hdri()
    build_world(sc, hdri, rot_deg=rot, strength=1.0)
    az, el = hdri_sun_dir(hdri, rot)
    sun = build_sun(az, max(el, math.radians(12)) if sun_el is None else math.radians(sun_el), sun_energy)
    if ground:
        g = build_ground(pad=pad)
        if grass: add_grass(g, **(grass if isinstance(grass, dict) else {}))
    render_setup(sc)
    return sc, sun, az


# ---------------- запуск шотов ----------------
def run(SHOTS, BUILDERS, out_dir, handle=8, anchors_dir=None):
    """Командная строка файла шотов:
      blender -b -P shots.py -- --shot A1                  # все кадры шота → out_dir/A1/0001.png …
      blender -b -P shots.py -- --shot all --still 0.5 --pct 40 --samples 12   # проверочный кадр из середины каждого
      blender -b -P shots.py -- --shot A1 --fr 40-55       # перерендер куска
      blender -b -P shots.py -- --shot A1 --save A1.blend  # сохранить сцену, чтобы открыть руками
    SHOTS = {"A1": (начало_с, конец_с), …} — по таймингу голоса. Длина шота = (конец − начало)·30 + handle кадров запаса."""
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--list" in a: print("SHOTS " + " ".join(SHOTS)); return
    if "--shot" not in a: return
    def arg(k, d=None, cast=str):
        return cast(a[a.index(k) + 1]) if k in a else d
    name = arg("--shot"); still = arg("--still", None, float); pct = arg("--pct", 100, int)
    samples = arg("--samples", None, int); out = arg("--out", out_dir)
    rng = tuple(int(x) for x in arg("--fr").split("-")) if "--fr" in a else None
    names = list(SHOTS) if name == "all" else name.split(",")
    for n in names:
        t0, t1 = SHOTS[n]
        N = round((t1 - t0) * FPS) + handle
        sc = BUILDERS[n](N)
        euler_bez_skachkov(sc)
        sc.frame_start, sc.frame_end = (rng if rng else (1, N))
        sc.render.resolution_percentage = pct
        if samples: sc.eevee.taa_render_samples = samples
        os.makedirs(out, exist_ok=True)
        if "--save" in a:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(arg("--save"))); print("SAVED", arg("--save")); return
        if anchors_dir and any(o.name.startswith("ANCHOR_") for o in bpy.data.objects):
            export_anchors(sc, os.path.join(anchors_dir, f"{n}.json"), N)
        if still is not None:
            f = max(1, min(N, int(round(1 + still * (N - handle - 1)))))
            sc.frame_set(f)
            kadr_report(sc, n)
            sc.render.filepath = os.path.join(out, f"{n}-still.png")
            quiet(bpy.ops.render.render, write_still=True)
            print("STILL", n, f, sc.render.filepath)
        else:
            sc.render.filepath = os.path.join(out, n) + os.sep
            sc.render.image_settings.file_format = 'PNG'
            quiet(bpy.ops.render.render, animation=True)
            print("DONE", n, N)
