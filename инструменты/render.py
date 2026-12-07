"""Рендер шотов Blender без Терминала руками: проверочный лист, полный рендер, перерендер куска. Mac и Windows.

  python render.py proverka ПАПКА_РОЛИКА/shots.py [--pct 40] [--samples 12] [--still 0.5]
        → кадр из середины каждого шота + проверка кадра кодом (KADR …) + ЛИСТ кадров: ПАПКА/кадры/лист.jpg
          Это смотрит критик ДО полного рендера: 40 % времени уходит на перерендеры, если этого не сделать.
  python render.py vse ПАПКА_РОЛИКА/shots.py [A1 A2 …] [--samples 24] [--skip A14]  (A14 — шот, который делает Higgsfield)
        → каждый шот отдельным Blender (по очереди), PNG → ПАПКА/кадры/<шот>/, mp4 → ПАПКА/шоты-mp4/<шот>.mp4, время → render-times.log
  python render.py kusok ПАПКА_РОЛИКА/shots.py A5 40-55   → перерендер кадров 40–55 шота A5 и пересборка его mp4
  python render.py smaz ВИДЕО.mp4 [ещё.mp4 …]                → одиночные размытые кадры («каша» на 1–3 кадра) в шоте или готовом ролике;
        vse и kusok делают это сами после каждого шота: ⚠ СМАЗ — чинить до сборки (код выхода 2)
  python render.py blender                                   → где Blender (проверка установки)
"""
import glob, os, pathlib, platform, shutil, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
WIN = platform.system() == "Windows"


def find_blender():
    b = os.environ.get("BLENDER") or shutil.which("blender")
    if b: return b
    cands = ["/Applications/Blender.app/Contents/MacOS/Blender",
             os.path.expanduser("~/Applications/Blender.app/Contents/MacOS/Blender")]
    if WIN:
        for root in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")):
            cands += sorted(glob.glob(os.path.join(root, "Blender Foundation", "Blender*", "blender.exe")), reverse=True)
            cands += sorted(glob.glob(os.path.join(root, "Programs", "Blender Foundation", "Blender*", "blender.exe")), reverse=True)
    for c in cands:
        if c and os.path.exists(c): return c
    sys.exit("Blender не найден. Mac: blender.org/download → перетащить в Программы. Windows: winget install -e --id BlenderFoundation.Blender")


def find_ffmpeg():
    f = shutil.which("ffmpeg")
    if f: return f
    sk = pathlib.Path.home() / ".claude" / "skills" / "montazh" / ".venv"
    for c in (sk / "bin" / "ffmpeg", sk / "Scripts" / "ffmpeg.exe", sk / "bin" / "ffmpeg.exe"):
        if c.exists(): return str(c)
    return None


class _Ochered:
    """Один Blender на машину: несколько чатов рендерят по очереди, а не душат ноутбук параллельно (ночная пачка 06.12.2026)."""
    def __enter__(self):
        self.f = None
        if WIN: return self
        import fcntl, tempfile
        self.f = open(os.path.join(tempfile.gettempdir(), "3d-roliki-render.lock"), "w")
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("ОЧЕРЕДЬ: Blender занят другим рендером, жду…", flush=True)
            fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        if self.f: self.f.close()


def blender(shots, *args, log=None):
    with _Ochered():
        return _blender(shots, *args, log=log)


def _blender(shots, *args, log=None):
    cmd = [find_blender(), "-b", "-noaudio", "-P", str(shots), "--", *args]
    if log:
        with open(log, "w", encoding="utf-8") as f:
            return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT).returncode
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in r.stdout.splitlines():
        if line.startswith(("KADR", "STILL", "DONE", "MODEL", "ANCHORS", "CRANE", "Error", "Traceback")) or "Error" in line:
            print(line)
    if r.returncode: print(r.stdout[-3000:], r.stderr[-3000:])
    return r.returncode


def sheet(folder, out):
    """Лист кадров с подписями (Pillow; есть в окружении монтажного движка)."""
    files = sorted(glob.glob(os.path.join(folder, "*-still.png")), key=lambda p: [int(t) if t.isdigit() else t for t in
                   __import__("re").split(r"(\d+)", os.path.basename(p))])
    if not files: print("нет проверочных кадров"); return
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        py = pathlib.Path.home() / ".claude/skills/montazh/.venv" / ("Scripts/python.exe" if WIN else "bin/python")
        if py.exists() and str(py) != sys.executable:
            subprocess.run([str(py), __file__, "_sheet", folder, out]); return
        sheet_blender(files, out); return
    ims = [Image.open(f).convert("RGB") for f in files]
    w, h = 360, 640; cols = min(8, len(ims)); rows = (len(ims) + cols - 1) // cols
    S = Image.new("RGB", (cols * w, rows * (h + 44)), (12, 12, 12)); d = ImageDraw.Draw(S)
    try: font = ImageFont.truetype("Arial.ttf", 30)
    except Exception: font = ImageFont.load_default()
    for i, (im, f) in enumerate(zip(ims, files)):
        x, y = (i % cols) * w, (i // cols) * (h + 44)
        S.paste(im.resize((w, h)), (x, y + 44))
        d.text((x + 10, y + 6), os.path.basename(f).replace("-still.png", ""), fill=(215, 255, 62), font=font)
    S.save(out, quality=88); print("ЛИСТ", out)


SHEET_PY = r'''
import bpy, sys, numpy as np
a = sys.argv[sys.argv.index("--") + 1:]; out, files = a[0], a[1:]
w, h = 360, 640; cols = min(8, len(files)); rows = (len(files) + cols - 1) // cols
S = np.zeros((rows * h, cols * w, 4), dtype=np.float32); S[..., 3] = 1
for i, f in enumerate(files):
    im = bpy.data.images.load(f); W, H = im.size
    px = np.array(im.pixels[:], dtype=np.float32).reshape(H, W, 4)
    ys = (np.arange(h) * H / h).astype(int); xs = (np.arange(w) * W / w).astype(int)
    r, c = i // cols, i % cols
    S[(rows - 1 - r) * h:(rows - r) * h, c * w:(c + 1) * w] = px[ys][:, xs]
img = bpy.data.images.new("sheet", cols * w, rows * h); img.pixels = S.ravel()
img.filepath_raw = out; img.file_format = "JPEG"; img.save()
'''


def sheet_blender(files, out):
    """Лист без Pillow — через сам Blender (подписей нет: шоты идут по порядку слева направо)."""
    tmp = pathlib.Path(out).with_suffix(".py"); tmp.write_text(SHEET_PY, encoding="utf-8")
    subprocess.run([find_blender(), "-b", "-noaudio", "-P", str(tmp), "--", out, *files], capture_output=True)
    tmp.unlink(missing_ok=True)
    print("ЛИСТ", out, "· порядок:", " ".join(os.path.basename(f).replace("-still.png", "") for f in files))


def encode(frames_dir, mp4):
    ff = find_ffmpeg()
    if not ff: print("нет ffmpeg — mp4 не собран, PNG лежат в", frames_dir); return
    os.makedirs(os.path.dirname(mp4), exist_ok=True)
    subprocess.run([ff, "-v", "error", "-y", "-framerate", "30", "-i", os.path.join(frames_dir, "%04d.png"),
                    "-c:v", "libx264", "-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p", mp4], check=False)
    print("MP4", mp4)


def smaz(video, okno=5, vo=1.6, plus=2.5):
    """Одиночные размытые кадры в готовом шоте или ролике: резкость кадра резко хуже соседей (скачок камеры или предмета
    на 1–3 кадра — «каша»). Ровное размытие от быстрого движения не ловит: оно держится много кадров подряд.
    Возвращает номера кадров (с 1). Правка автора, ролик 109: такой кадр зритель видит сразу."""
    ff = find_ffmpeg()
    if not ff or not os.path.isfile(video): return []
    r = subprocess.run([ff, "-v", "error", "-i", video, "-vf", "scale=360:-2,blurdetect,metadata=print:file=-", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    v = [float(l.split("=")[1]) for l in r.stdout.splitlines() if l.startswith("lavfi.blur=")]
    bad = []
    for i, x in enumerate(v):
        nb = sorted(v[max(0, i - okno):i] + v[i + 1:i + 1 + okno])
        if not nb: continue
        base = nb[len(nb) // 3]                        # нижняя треть соседей: устойчиво, когда смазанных кадров несколько подряд
        if x > base * vo and x > base + plus: bad.append(i + 1)
    return bad


def smaz_report(video, name=""):
    bad = smaz(video)
    if bad:
        print(f"⚠ СМАЗ {name or os.path.basename(video)}: размытые кадры {bad[:20]}{' …' if len(bad) > 20 else ''} "
              f"(секунды {', '.join(sorted({f'{(b - 1) / 30:.1f}' for b in bad})[:12])}). Смотри эти кадры и чини ДО сборки: "
              f"скачок камеры (PAN/EULER в логе шота) или предмет вплотную к камере.")
    else:
        print(f"СМАЗ {name or os.path.basename(video)}: чисто")
    return bad


def opt(a, k, d):
    return a[a.index(k) + 1] if k in a else d


def main():
    a = sys.argv[1:]
    if not a: print(__doc__); return
    cmd = a[0]
    if cmd == "_sheet": sheet(a[1], a[2]); return
    if cmd == "blender": print(find_blender()); subprocess.run([find_blender(), "-b", "--version"]); return
    if cmd == "smaz": sys.exit(2 if any([smaz_report(v) for v in a[1:]]) else 0)
    shots = pathlib.Path(a[1]).resolve(); rolik = shots.parent; kadry = rolik / "кадры"
    if cmd == "proverka":
        t = time.time()
        blender(shots, "--shot", opt(a, "--shot", "all"), "--still", opt(a, "--still", "0.5"),
                "--pct", opt(a, "--pct", "40"), "--samples", opt(a, "--samples", "12"))
        sheet(str(kadry), str(kadry / "лист.jpg"))
        print(f"проверка за {int(time.time() - t)} с")
    elif cmd == "vse":
        vals = {opt(a, k, None) for k in ("--samples", "--skip")}
        names = [x for x in a[2:] if not x.startswith("--") and x not in vals]
        if not names:
            r = subprocess.run([find_blender(), "-b", "-noaudio", "-P", str(shots), "--", "--list"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            names = next(l for l in r.stdout.splitlines() if l.startswith("SHOTS ")).split()[1:]
            names = [n for n in names if n not in opt(a, "--skip", "").split(",")]
        kadry.mkdir(parents=True, exist_ok=True)
        plohie = []
        for n in names:
            t = time.time()
            rc = blender(shots, "--shot", n, "--samples", opt(a, "--samples", "24"), log=str(kadry / f"{n}.log"))
            cnt = len(glob.glob(str(kadry / n / "*.png")))
            line = f"{time.strftime('%H:%M')} {n} {int(time.time() - t)}s {cnt} кадров{' ОШИБКА — см. кадры/' + n + '.log' if rc else ''}"
            print(line); open(rolik / "render-times.log", "a", encoding="utf-8").write(line + "\n")
            encode(str(kadry / n), str(rolik / "шоты-mp4" / f"{n}.mp4"))
            bad = smaz_report(str(rolik / "шоты-mp4" / f"{n}.mp4"), n)
            if bad:
                plohie.append(n); open(rolik / "render-times.log", "a", encoding="utf-8").write(f"  ⚠ СМАЗ {n}: кадры {bad[:20]}\n")
        if plohie: print("⚠ ШОТЫ СО СМАЗОМ:", " ".join(plohie), "— не собирать ролик, пока не починены"); sys.exit(2)
    elif cmd == "kusok":
        n, fr = a[2], a[3]
        blender(shots, "--shot", n, "--fr", fr, "--samples", opt(a, "--samples", "24"))
        encode(str(kadry / n), str(rolik / "шоты-mp4" / f"{n}.mp4"))
        if smaz_report(str(rolik / "шоты-mp4" / f"{n}.mp4"), n): sys.exit(2)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
