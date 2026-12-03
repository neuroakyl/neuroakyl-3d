// Выноска, приклеенная к точке 3D-сцены: точка → линия с изломом → плашка с подписью и (по желанию) числом-счётчиком.
// Координаты точки по кадрам даёт Blender: os.anchor("ИМЯ", …) в шоте → render.py пишет ПАПКА/якоря/<шот>.json.
// Положи этот файл в src/kit/ монтажного проекта (навык montazh), JSON — рядом, и вставь поверх клипа шота:
//
//   import a4 from "../якоря/A4.json";
//   <Sequence from={fr(9.0)} durationInFrames={fr(3.5)}>
//     <Video src={staticFile("shots/A4.mp4")} />
//     <Vynoska data={a4} name="PIROG_1" label="Утеплитель" value={150} unit="мм" at={20} side="right" />
//   </Sequence>
//
// Правила (вкус): одна-две выноски одновременно, не больше; появляются на слове из голоса (at = кадр слова в шоте);
// плашка не на главном предмете и не в нижних 20 % кадра (там подпись Instagram); текст — 1–3 слова, крупно.
import React from "react";
import { interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";

type Anchors = { fps: number; w: number; h: number; frames: number; anchors: Record<string, [number, number, number][]> };

export const Vynoska: React.FC<{
  data: Anchors;
  name: string;          // имя якоря без ANCHOR_
  label: string;         // подпись: 1–3 слова
  value?: number;        // число — досчитывается от 0
  unit?: string;         // «мм», «м», «сом», «%»
  at?: number;           // кадр шота, когда выноска появляется
  side?: "left" | "right";
  dx?: number;           // длина горизонтального плеча, px
  dy?: number;           // подъём излома, px (минус — вверх)
  color?: string;        // акцент бренда
  skip?: number;         // если клип шота обрезан с начала — сколько кадров пропущено
}> = ({ data, name, label, value, unit = "", at = 0, side = "right", dx = 170, dy = -120, color = "#D7FF3E", skip = 0 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const pts = data.anchors[name];
  if (!pts) return null;
  const i = Math.max(0, Math.min(pts.length - 1, frame + skip));
  const [x, y, vis] = pts[i];
  if (!vis || frame < at) return null;
  const t = frame - at;
  const k = spring({ frame: t, fps, config: { damping: 18, stiffness: 140 } });   // 0→1 мягко
  // не влезает в кадр — выноска сама уходит на другую сторону
  const sd = side === "right" ? (x + 40 + dx + 330 > data.w ? "left" : "right") : (x - 40 - dx - 330 < 0 ? "right" : "left");
  const s = sd === "right" ? 1 : -1;
  const ex = x + s * 40, ey = y + dy;                    // излом
  const lx = ex + s * dx * k;                            // конец плеча
  const num = value === undefined ? null : Math.round(interpolate(t, [4, 4 + fps * 0.8], [0, value], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }));
  const len1 = Math.hypot(ex - x, ey - y);
  const p1 = Math.min(1, k * 2), p2 = Math.max(0, k * 2 - 1);
  return (
    <div style={{ position: "absolute", inset: 0, pointerEvents: "none" }}>
      <svg width={data.w} height={data.h} style={{ position: "absolute", inset: 0 }}>
        <circle cx={x} cy={y} r={10 * Math.min(1, k * 3)} fill={color} />
        <circle cx={x} cy={y} r={10 + 26 * k} fill="none" stroke={color} strokeWidth={3} opacity={1 - k} />
        <line x1={x} y1={y} x2={x + (ex - x) * p1} y2={y + (ey - y) * p1} stroke={color} strokeWidth={5} strokeLinecap="round" />
        {p2 > 0 && <line x1={ex} y1={ey} x2={ex + (lx - ex) * p2} y2={ey} stroke={color} strokeWidth={5} strokeLinecap="round" />}
      </svg>
      <div style={{
        position: "absolute", top: ey - 92, left: sd === "right" ? ex + 12 : undefined, right: sd === "left" ? data.w - ex + 12 : undefined,
        opacity: interpolate(t, [6, 12], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }),
        transform: `translateY(${(1 - k) * 18}px)`, textAlign: sd === "right" ? "left" : "right",
        fontFamily: "Montserrat, Arial, sans-serif", color: "#fff", textShadow: "0 3px 14px rgba(0,0,0,.65)", whiteSpace: "nowrap",
      }}>
        {num !== null && <div style={{ fontSize: 76, fontWeight: 900, lineHeight: 1, color }}>{num.toLocaleString("ru-RU")}{unit && <span style={{ fontSize: 44 }}> {unit}</span>}</div>}
        <div style={{ fontSize: 44, fontWeight: 800, lineHeight: 1.1, textTransform: "uppercase" }}>{label}</div>
      </div>
    </div>
  );
};

// Подпись размерной линии из Blender (os.dim_line("DLINA", …)): число над серединой линии.
export const Razmer: React.FC<{ data: Anchors; name: string; text: string; at?: number; color?: string; skip?: number }> =
  ({ data, name, text, at = 0, color = "#D7FF3E", skip = 0 }) => {
    const frame = useCurrentFrame();
    const pts = data.anchors[name];
    if (!pts || frame < at) return null;
    const [x, y, vis] = pts[Math.max(0, Math.min(pts.length - 1, frame + skip))];
    if (!vis) return null;
    const o = interpolate(frame - at, [0, 8], [0, 1], { extrapolateRight: "clamp" });
    return (
      <div style={{ position: "absolute", left: x, top: y - 70, transform: `translate(-50%, 0) scale(${0.8 + 0.2 * o})`, opacity: o,
        fontFamily: "Montserrat, Arial, sans-serif", fontWeight: 900, fontSize: 64, color, textShadow: "0 3px 14px rgba(0,0,0,.7)" }}>
        {text}
      </div>
    );
  };
