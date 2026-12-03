"""Пример ролика: «Дом напечатали на 3D-принтере за сутки» — 6 шотов, на них видно весь метод.
Копируй этот файл в папку своего ролика и меняй SHOTS (тайминги по голосу) и функции shot_*.

  python ~/.claude/skills/3d-roliki/инструменты/render.py proverka shots.py     # лист проверочных кадров (~2–4 мин)
  python ~/.claude/skills/3d-roliki/инструменты/render.py vse shots.py          # полный рендер всех шотов

Нужно в библиотеке: HDRI неба (python инструменты/assets.py hdri kloofendal_48d_partly_cloudy_puresky). Моделей не нужно —
всё строится кодом. Свою технику (кран, миксер, экскаватор) добавляй моделью Sketchfab (см. SKILL.md, «Ассеты»).
"""
import importlib.util, math, os, sys
SK = os.path.expanduser("~/.claude/skills/3d-roliki/blender")
if not os.path.isdir(SK):   # запуск прямо из репозитория навыка
    SK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "blender")
_s = importlib.util.spec_from_file_location("stroyka", os.path.join(SK, "stroyka.py"))
st = importlib.util.module_from_spec(_s); _s.loader.exec_module(st)
o = st.os_                      # основа: камера, свет, материалы, инфографика, рендер
import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
FPS = o.FPS

# Шоты по таймингу голоса (секунды из разметки слов). Крупность — в комментарии: общих и средних — большинство.
SHOTS = {
    "A1": (0.0, 3.0),    # ОБЩИЙ 3/4, облёт: принтер печатает, стены растут таймлапсом (хук: главный предмет с 1-й секунды)
    "A2": (3.0, 6.0),    # ДАЛЬНИЙ сверху: план дома дорастает, размерные линии 12 м × 8,4 м (инфографика)
    "A3": (6.0, 9.0),    # КРУПНЫЙ (единственный): сопло кладёт валик — главная деталь
    "A4": (9.0, 12.5),   # СРЕДНИЙ, тёмная студия: разрез стены «пирог», слои разъезжаются, выноски в монтаже
    "A5": (12.5, 16.0),  # ОБЩИЙ: для сравнения — многоэтажка растёт по этажам
    "A6": (16.0, 19.0),  # ОБЩИЙ, отъезд: готовый дом на закате, свет в окнах
}

PLAN = None
def plan():
    global PLAN
    if PLAN is None: PLAN = st.PrintPlan()
    return PLAN


def dom_scene(N, grass_rect=(-30, 30, -35, 25), rot=150.0, printer=True, glav=True):
    sc, sun, az = o.build_env(rot=rot, grass=dict(rect=grass_rect))
    st.build_slab()
    walls, md = st.build_walls(plan())
    pr = st.build_printer() if printer else None
    if glav: o.glavnoe(walls, *([pr[0]] if pr else []))
    return dict(sc=sc, sun=sun, az=az, walls=walls, md=md, printer=pr)


def progress(R, N, fn):
    st.set_progress(R["md"], N, fn)
    if R["printer"]: st.animate_printer(plan(), R["printer"], N, fn)


def shot_A1(N):
    """Хук: стены растут таймлапсом (6 → 30 слоёв), облёт 20° за шот, тени бегут. Motion blur выключен: в таймлапсе — шлейф."""
    R = dom_scene(N)
    progress(R, N, lambda u: 6.0 + 24.0 * u)
    R["sc"].render.use_motion_blur = False
    o.sun_sweep(R["sun"], R["az"], N, 25, 30, 26)
    cam = o.new_cam(22)
    o.bake_cam(cam, N, o.orbit((0, 0, 0), 24.0, -128, -110, 7.5, 8.0), lambda u: (0.0, -0.3, 1.6))
    return R["sc"]


def shot_A2(N):
    """Сверху: план дорастает, размерные линии вырастают по очереди. Подписи «12 м» и «8,4 м» — в монтаже по якорям."""
    R = dom_scene(N, grass_rect=(-25, 25, -25, 25))
    progress(R, N, lambda u: 30.0 + 40.0 * min(1.0, u * 1.2))
    R["sc"].render.use_motion_blur = False
    z = st.SLAB_TOP + st.WALL_H + 0.4
    o.dim_line("DLINA", (-st.W / 2, -st.D / 2 - 1.2, z), (st.W / 2, -st.D / 2 - 1.2, z), f0=int(N * 0.25), dur=18, r=0.09, tick=0.8, strength=3.5)
    o.dim_line("SHIRINA", (st.W / 2 + 1.2, -st.D / 2, z), (st.W / 2 + 1.2, st.D / 2, z), f0=int(N * 0.45), dur=18, r=0.09, tick=0.8, strength=3.5)
    cam = o.new_cam(24)
    o.bake_cam(cam, N, lambda u: (2.5 * math.cos(math.radians(-15 + 20 * u)), -6.0 + 2.5 * math.sin(math.radians(-15 + 20 * u)), 30.0 + 2.0 * u),
               lambda u: (0, -1.0, 0))
    return R["sc"]


def shot_A3(N):
    """Крупный: камера едет за соплом, малая глубина резкости. Скорость сопла — реальная (≈1 м/с)."""
    R = dom_scene(N, grass_rect=(-20, 20, -25, 5), glav=False)
    o.glavnoe(bpy.data.objects["PR_HEAD"])
    k = 40; pl = plan()
    P0 = k + 0.05; v = 1.0 / 85.0          # ≈85 м пути в слое → 1 м/с
    fn = lambda u: P0 + v * (u * (N - 1) / FPS)
    progress(R, N, fn)
    def pos(u):
        p = pl.nozzle(fn(u)); return (p.x + 1.0, p.y - 0.8, p.z + 0.25)
    def tgt(u):
        p = pl.nozzle(fn(u)); return (p.x - 0.1, p.y + 0.05, p.z + 0.04)
    cam = o.new_cam(35, fstop=2.8, focus_dist=1.3)
    o.bake_cam(cam, N, pos, tgt)
    return R["sc"]


def shot_A4(N):
    """Инфографика: разрез стены в тёмной студии. Слои разъезжаются на трети шота; у каждого якорь для выноски в монтаже."""
    sc, sun, az = o.build_env(grass=False)
    o.dark_studio(sc, key=(4, -3, 5), target=(0, 0.3, 1.0))
    layers = [("Бетон 3D-печати", 0.06, (0.32, 0.31, 0.29)), ("Утеплитель", 0.15, (0.95, 0.62, 0.22)),
              ("Бетон 3D-печати", 0.06, (0.32, 0.31, 0.29)), ("Штукатурка", 0.02, (0.85, 0.83, 0.78))]
    objs = st.wall_layers(layers, height=2.0, width=1.6, spread_at=int(N * 0.3), gap=0.45)
    o.glavnoe(*objs)
    cam = o.new_cam(30)
    o.bake_cam(cam, N, lambda u: o.lerp((3.2, -2.6, 1.9), (3.0, -2.1, 1.7), o.ease(u)), lambda u: (0, 0.15, 0.95))
    return sc


def shot_A5(N):
    """Сравнение масштаба: 12-этажка вырастает по этажам за 80 % шота, медленный облёт снизу 3/4."""
    sc, sun, az = o.build_env(rot=120.0, grass=dict(rect=(-45, 45, -45, 45), pad=(14.0, 11.0)))
    floors = st.tower(floors=12, w=20, d=13, h=3.0, facade=True)
    st.grow_floors(floors, 1, int(N * 0.8))
    o.glavnoe(*floors)
    sc.render.use_motion_blur = False
    cam = o.new_cam(20)
    o.bake_cam(cam, N, o.orbit((0, 0, 0), 46.0, -125, -105, 6.0, 9.0), lambda u: (0, 0, 14.0))
    return sc


def shot_A6(N):
    """Финал: готовый дом на закате, тёплый свет в окнах, камера отъезжает и поднимается."""
    R = dom_scene(N, printer=False)
    st.set_progress(R["md"], N, lambda u: float(st.NL))
    h = st.finished_house(roof=True, windows=True, glow=3.0)
    st.interior_lights(80)
    st.site_props()
    o.golden_hour(R["sc"], R["sun"], R["az"] + math.radians(40), el=7.0)
    o.glavnoe(R["walls"])
    cam = o.new_cam(24)
    o.bake_cam(cam, N, lambda u: o.lerp((-6.5, -16.0, 2.2), (-9.5, -23.0, 5.0), o.ease(u)),
               lambda u: o.lerp((0, 0, 2.0), (0, 0, 1.6), o.ease(u)))
    return R["sc"]


BUILDERS = {k: globals()["shot_" + k] for k in SHOTS}
o.run(SHOTS, BUILDERS, out_dir=os.path.join(HERE, "кадры"), anchors_dir=os.path.join(HERE, "якоря"))
