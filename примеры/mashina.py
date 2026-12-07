"""Машина на ходу из чужой модели: колёса на своих осях, каждое идёт по земле, кузов плавный. Заготовка из ролика 109.

Как брать: скопируй функции в файл сцены своего ролика (там, где у тебя `o` = osnova и функция рельефа `H(x, y)` → высота земли).
  1. Модель: нос вдоль +Y, низ колёс на z = 0. Колёса — отдельные объекты. Если в модели они одним мешем с другими деталями,
     вырежи каждый угол `_split(меш, правило, имя)` и отдай в `_wheel(кусок, корень, имя)`: он найдёт ось по круглым деталям
     (диск, ступица), вернёт кузову всё, что дальше радиуса шины, и напечатает `MODEL wheel … ось … макс. от оси` —
     «макс. от оси» должен равняться радиусу. Потом `w["mount"] = tuple(w.location)`.
  2. Путь: `path(t) -> (x, y, yaw)`; `WB`, `TW` — полубаза и полуколея твоей машины.
  3. `drive(корень, колёса, N, path, lead=20)` — ключи корпуса и колёс на каждый кадр.
Проверка: черновик всех кадров шота и лист «каждый 5–8-й кадр» (см. SKILL.md §6, п. 3).
"""
import bpy, bmesh, math
from mathutils import Vector, Matrix

FPS = 30
# o = osnova (см. примеры рядом), H(x, y) — высота земли в твоей сцене


def _split(ob, rule, name):
    """Отрезает грани по правилу (центр грани) в новый объект."""
    bm = bmesh.new(); bm.from_mesh(ob.data)
    sel = [f for f in bm.faces if rule(f.calc_center_median())]
    if not sel or len(sel) == len(bm.faces): bm.free(); return None
    keep = set(f.index for f in sel)
    me2 = ob.data.copy(); bm2 = bmesh.new(); bm2.from_mesh(me2)
    bmesh.ops.delete(bm2, geom=[f for f in bm2.faces if f.index not in keep], context='FACES')
    bm2.to_mesh(me2); bm2.free()
    bmesh.ops.delete(bm, geom=sel, context='FACES'); bm.to_mesh(ob.data); bm.free()
    t = bpy.data.objects.new(name, me2); bpy.context.scene.collection.objects.link(t)
    return t



def _islands(me):
    """Связные куски меша: [(центр габарита, размер габарита, число вершин)]."""
    bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
    seen = set(); out = []
    for v in bm.verts:
        if v.index in seen: continue
        st = [v]; seen.add(v.index); mn = v.co.copy(); mx = v.co.copy(); n = 0
        while st:
            a = st.pop(); n += 1
            for i in range(3): mn[i] = min(mn[i], a.co[i]); mx[i] = max(mx[i], a.co[i])
            for e in a.link_edges:
                b = e.other_vert(a)
                if b.index not in seen: seen.add(b.index); st.append(b)
        out.append(((mn + mx) / 2, mx - mn, n))
    bm.free()
    return out


def _wheel(w, r, name):
    """Колесо из вырезанного угла: ось — по круглым деталям (диск, ступица), а НЕ по габариту куска;
    всё, что дальше радиуса шины (брызговики, рычаги), возвращается кузову и не крутится. Грабля 109: габарит куска
    был 2–3 м по длине, ось уезжала до 0,5 м — колесо болталось и из-под машины летели обломки."""
    rnd = [(c, e) for c, e, n in _islands(w.data) if n >= 30 and e.y > 0.3 and abs(e.y - e.z) < 0.06 and e.x < 0.45]
    if not rnd: return None
    cy = sorted(c.y for c, e in rnd)[len(rnd) // 2]; cz = sorted(c.z for c, e in rnd)[len(rnd) // 2]
    rad = cz                                                     # низ шины стоит на z=0
    rest = _split(w, lambda c: math.hypot(c.y - cy, c.z - cz) > rad * 1.04, name + "_rest")
    if rest: rest.parent = r
    vs = [v.co for v in w.data.vertices]
    cx = (min(v.x for v in vs) + max(v.x for v in vs)) / 2
    c = Vector((cx, cy, cz))
    w.data.transform(Matrix.Translation(-c)); w.location = c; w.parent = r
    ex = max(math.hypot(v.co.y, v.co.z) for v in w.data.vertices)
    w["rad"] = rad
    print("MODEL wheel", name, "ось", tuple(round(x, 3) for x in c), "радиус", round(rad, 3), "макс. от оси", round(ex, 3),
          "круглых деталей", len(rnd), "возвращено кузову", len(rest.data.polygons) if rest else 0)
    return w


WB, TW = 1.65, 0.92      # полубаза и полуколея «Тигра»


def pose(x, y, yaw):
    fwd = Vector((-math.sin(yaw), math.cos(yaw))); right = Vector((math.cos(yaw), math.sin(yaw)))
    p = Vector((x, y))
    zf = (H(*(p + fwd * WB + right * TW)) + H(*(p + fwd * WB - right * TW))) / 2
    zr = (H(*(p - fwd * WB + right * TW)) + H(*(p - fwd * WB - right * TW))) / 2
    zq = (H(*(p + right * TW + fwd * WB)) + H(*(p + right * TW - fwd * WB))) / 2
    zl = (H(*(p - right * TW + fwd * WB)) + H(*(p - right * TW - fwd * WB))) / 2
    return (zf + zr) / 2, math.atan2(zf - zr, 2 * WB), math.atan2(zq - zl, 2 * TW) * 0.8



def _gauss(vals, sigma):
    """Сглаживание без запаздывания (окно в обе стороны): путь известен заранее, фильтр «в догонку» топил бы машину в гребне."""
    r = int(sigma * 3); k = [math.exp(-0.5 * (i / sigma) ** 2) for i in range(-r, r + 1)]; n = len(vals); out = []
    for i in range(n):
        a = 0.0; w = 0.0
        for j, kk in enumerate(k):
            q = min(n - 1, max(0, i + j - r)); a += vals[q] * kk; w += kk
        out.append(a / w)
    return out


def drive(root, wheels, N, path, f0=1, lead=0):
    """Корпус по рельефу вдоль path(t)->(x,y,yaw): высота и наклоны сглажены без запаздывания (плавно, не дёргается на кочках);
    каждое колесо само идёт по земле на ходе подвески и крутится по пройденному пути вокруг своей оси."""
    from mathutils import Euler
    PAD = 22
    fr = list(range(f0 - lead - PAD, f0 + N + PAD))
    raw = []
    for f in fr:
        x, y, yaw = path((f - f0) / FPS); z, pitch, roll = pose(x, y, yaw); raw.append((x, y, yaw, z, pitch, roll))
    zs = _gauss([r[3] for r in raw], 4.0); ps = _gauss([r[4] for r in raw], 7.0); rs = _gauss([r[5] for r in raw], 7.0)
    mounts = [(w, Vector(w["mount"]) if "mount" in w else Vector(w.location)) for w in wheels]
    dzs = {w.name: [] for w in wheels}; dist = [0.0]
    for i, f in enumerate(fr):
        x, y, yaw = raw[i][:3]
        if i: dist.append(dist[-1] + math.hypot(x - raw[i - 1][0], y - raw[i - 1][1]))
        M = Matrix.Translation((x, y, zs[i] + 0.03)) @ Euler((ps[i], -rs[i], yaw), 'XYZ').to_matrix().to_4x4()
        for w, m in mounts:
            wp = M @ m
            dzs[w.name].append(max(-0.26, min(0.22, H(wp.x, wp.y) + w["rad"] - wp.z)))      # ход подвески
    for w in wheels: dzs[w.name] = _gauss(dzs[w.name], 1.0)
    for i, f in enumerate(fr):
        if f < f0 - lead or f >= f0 + N: continue
        x, y, yaw = raw[i][:3]
        root.location = (x, y, zs[i] + 0.03); root.rotation_euler = (ps[i], -rs[i], yaw)
        root.keyframe_insert("location", frame=f); root.keyframe_insert("rotation_euler", frame=f)
        for w, m in mounts:
            w.location = (m.x, m.y, m.z + dzs[w.name][i]); w.keyframe_insert("location", frame=f)
            w.rotation_euler = (-dist[i] / max(0.3, w["rad"]), 0, 0); w.keyframe_insert("rotation_euler", frame=f)
    o.linear(root)
    for w in wheels: o.linear(w)


