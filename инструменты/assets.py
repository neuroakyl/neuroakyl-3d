"""Бесплатные качественные 3D-ассеты в библиотеку (LIB3D или ~/Projects/3d-библиотека).

Poly Haven (CC0 — можно всё, автора указывать не нужно, ключ не нужен):
  python assets.py hdri kloofendal_48d_partly_cloudy_puresky [--res 2k]   — небо (HDRI) → LIB/hdri/
  python assets.py ph-search "construction" [--t models|hdris|textures]      — поиск по Poly Haven
  python assets.py ph-get <id> [--res 2k]                                    — модель или текстура glTF → LIB/<id>/
Sketchfab (тысячи моделей техники, зданий, людей; нужен бесплатный ключ SKETCHFAB_TOKEN):
  python assets.py sketchfab-search "excavator" [--n 15]                     — только скачиваемые, по лайкам, с лицензией
  python assets.py sketchfab-get <UID> <папка>                                — glTF → LIB/<папка>/ + license.txt
Лицензии: CC0 — свободно; CC BY — автора в подпись к ролику («3D: имя_автора, Sketchfab»); NC (некоммерческая) — НЕ брать
для рекламы и клиентов; фан-арт игр/фильмов и «рипы» из игр (имена частей SK_…_LOD0) — не брать вообще.
"""
import argparse, io, json, os, pathlib, sys, urllib.parse, urllib.request, zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = {"User-Agent": "neuroakyl-3d/1.0"}


def lib():
    p = os.environ.get("LIB3D")
    lj = ROOT / "local.json"
    if not p and lj.exists():
        try: p = json.loads(lj.read_text(encoding="utf-8")).get("lib")
        except Exception: p = None
    d = pathlib.Path(os.path.expanduser(p or "~/Projects/3d-библиотека"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def key(name):
    """Ключ из окружения, ~/.claude/.env или .env навыка. Значение никогда не печатаем."""
    if os.environ.get(name): return os.environ[name]
    for f in (pathlib.Path.home() / ".claude" / ".env", ROOT / ".env"):
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith(name + "="):
                    v = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if v: return v
    sys.exit(f"нет ключа {name}: sketchfab.com → войти → Settings → Password & API → API Token; вставить в ~/.claude/.env строкой {name}=…")


def get(url, headers=None, timeout=180):
    return urllib.request.urlopen(urllib.request.Request(url, headers={**UA, **(headers or {})}), timeout=timeout)


def download(url, dest):
    dest = pathlib.Path(dest); dest.parent.mkdir(parents=True, exist_ok=True)
    with get(url) as r, open(dest, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b: break
            f.write(b)
    return dest


# ---------- Poly Haven ----------
def ph_hdri(id_, res):
    files = json.load(get(f"https://api.polyhaven.com/files/{id_}"))
    h = files["hdri"].get(res) or files["hdri"]["2k"]
    url = h["hdr"]["url"]
    out = download(url, lib() / "hdri" / os.path.basename(url))
    print(f"{out} · {out.stat().st_size // 1024 // 1024} МБ · CC0 Poly Haven")


def ph_search(q, t):
    data = json.load(get(f"https://api.polyhaven.com/assets?t={t}"))
    ql = q.lower(); hits = []
    for id_, a in data.items():
        text = " ".join([id_, a.get("name", ""), " ".join(a.get("tags", [])), " ".join(a.get("categories", []))]).lower()
        if all(w in text for w in ql.split()): hits.append((a.get("download_count", 0), id_, a.get("name", "")))
    for dc, id_, name in sorted(hits, reverse=True)[:25]:
        print(f"{id_:<45} {dc:>7}  {name}")
    if not hits: print("ничего; попробуй по-английски одно слово (brick, concrete, wood, sky, city)")


def ph_get(id_, res):
    files = json.load(get(f"https://api.polyhaven.com/files/{id_}"))
    g = files.get("gltf")
    if not g: sys.exit(f"у {id_} нет glTF (это HDRI? тогда: assets.py hdri {id_})")
    g = g.get(res) or g.get("2k") or next(iter(g.values()))
    main = g["gltf"]; d = lib() / id_
    download(main["url"], d / os.path.basename(main["url"]))
    for rel, inc in (main.get("include") or {}).items():
        download(inc["url"], d / rel)
    (d / "license.txt").write_text(f"title: {id_}\nsource: https://polyhaven.com/a/{id_}\nlicense: CC0\n", encoding="utf-8")
    print(f"{d} · CC0 Poly Haven")


# ---------- Sketchfab ----------
API = "https://api.sketchfab.com/v3"


def sf_search(q, n):
    u = f"{API}/search?type=models&downloadable=true&sort_by=-likeCount&count={n}&q={urllib.parse.quote(q)}"
    print(f"{'UID':<34} {'полигонов':>9}  {'лицензия':<20} {'лайки':>6} | название | автор")
    for m in json.load(get(u))["results"]:
        lic = (m.get("license") or {}).get("label", "-")
        print(m["uid"], f"{m['faceCount']:>9}", f" {lic[:20]:<20}", f"{m['likeCount']:>6}", "|", m["name"][:45], "|", m["user"]["username"])


def sf_get(uid, folder):
    info = json.load(get(f"{API}/models/{uid}"))
    links = json.load(get(f"{API}/models/{uid}/download", {"Authorization": "Token " + key("SKETCHFAB_TOKEN")}))
    g = links.get("gltf") or {}
    if not g.get("url"): sys.exit(f"нет glTF для {uid}: {list(links)}")
    data = get(g["url"]).read()
    out = lib() / folder; out.mkdir(parents=True, exist_ok=True)
    zipfile.ZipFile(io.BytesIO(data)).extractall(out)
    l = info.get("license") or {}
    (out / "license.txt").write_text(f"title: {info['name']}\nauthor: {info['user']['username']}\nsource: {info.get('viewerUrl')}\n"
                                     f"license: {l.get('label')}\n", encoding="utf-8")
    gl = next(out.rglob("*.gltf"), None) or next(out.rglob("*.glb"), None)
    print(f"{gl or out} · {len(data) // 1024} КБ · {info['name']} — {info['user']['username']} · {l.get('label')}")
    if l.get("label", "").find("NonCommercial") >= 0: print("⚠ некоммерческая лицензия: в рекламу и клиентам нельзя")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = ap.add_subparsers(dest="cmd", required=True)
    p = s.add_parser("hdri"); p.add_argument("id"); p.add_argument("--res", default="2k")
    p = s.add_parser("ph-search"); p.add_argument("q"); p.add_argument("--t", default="models")
    p = s.add_parser("ph-get"); p.add_argument("id"); p.add_argument("--res", default="2k")
    p = s.add_parser("sketchfab-search"); p.add_argument("q"); p.add_argument("--n", type=int, default=15)
    p = s.add_parser("sketchfab-get"); p.add_argument("uid"); p.add_argument("folder")
    s.add_parser("where")
    a = ap.parse_args()
    if a.cmd == "hdri": ph_hdri(a.id, a.res)
    elif a.cmd == "ph-search": ph_search(a.q, a.t)
    elif a.cmd == "ph-get": ph_get(a.id, a.res)
    elif a.cmd == "sketchfab-search": sf_search(a.q, a.n)
    elif a.cmd == "sketchfab-get": sf_get(a.uid, a.folder)
    elif a.cmd == "where": print(lib())


if __name__ == "__main__":
    main()
