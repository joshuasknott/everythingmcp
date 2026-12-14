// All scenery is painted on a 640 x 360 pixel grid. The only external artwork
// in the yard is the four official vector marks on the carriages and signal.
const rail = {
  portal: 546,
  junction: 426,
} as const;
export const W = 640,
  H = 360;
export const signalTile = { x: 552, y: 165, size: 24 };
export const portal = rail.portal;
export const lampPosts = [
  { x: 48, foot: 281, height: 43 },
  { x: 253, foot: 308, height: 62 },
  { x: 411, foot: 280, height: 50 },
  { x: 606, foot: 326, height: 68 },
];
const lanes = [231, 273, 316];
const mainLine = 259;
const sat = (v: number) => Math.max(0, Math.min(1, v));
export function railY(lane: number, x: number) {
  const start = [152, 192, 127][lane];
  const t = sat((x - start) / (rail.junction - start));
  return lanes[lane] + (mainLine - lanes[lane]) * t * t * (3 - 2 * t);
}
type Ctx = CanvasRenderingContext2D;
function canvas(w = W, h = H) {
  const el = document.createElement("canvas");
  el.width = w;
  el.height = h;
  return el;
}
function ctx(el: HTMLCanvasElement) {
  const c = el.getContext("2d")!;
  c.imageSmoothingEnabled = false;
  return c;
}
function seeded(seed: number) {
  return () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
}
function box(
  c: Ctx,
  x: number,
  y: number,
  w: number,
  h: number,
  color: string,
) {
  c.fillStyle = color;
  c.fillRect(Math.round(x), Math.round(y), Math.round(w), Math.round(h));
}
function oval(
  c: Ctx,
  x: number,
  y: number,
  rx: number,
  ry: number,
  color: string,
) {
  // Scanlines give even very small foliage, stars and rivets hard pixel edges.
  c.fillStyle = color;
  for (let row = -ry; row <= ry; row++) {
    const dx = Math.round(
      rx * Math.sqrt(Math.max(0, 1 - (row * row) / (ry * ry))),
    );
    c.fillRect(Math.round(x) - dx, Math.round(y + row), 2 * dx + 1, 1);
  }
}
function line(
  c: Ctx,
  x0: number,
  y0: number,
  x1: number,
  y1: number,
  color: string,
) {
  const steps = Math.max(
    1,
    Math.ceil(Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0))),
  );
  c.fillStyle = color;
  for (let i = 0; i <= steps; i++)
    c.fillRect(
      Math.round(x0 + ((x1 - x0) * i) / steps),
      Math.round(y0 + ((y1 - y0) * i) / steps),
      1,
      1,
    );
}
function bloom(
  c: Ctx,
  x: number,
  y: number,
  r: number,
  color: string,
  strength: number,
) {
  const g = c.createRadialGradient(x, y, 0, x, y, r);
  g.addColorStop(0, "rgba(" + color + "," + strength + ")");
  g.addColorStop(0.27, "rgba(" + color + "," + strength * 0.43 + ")");
  g.addColorStop(1, "rgba(" + color + ",0)");
  c.fillStyle = g;
  c.fillRect(x - r, y - r, r * 2, r * 2);
}
function makeSky() {
  const el = canvas(),
    c = ctx(el),
    rand = seeded(1865);
  const g = c.createLinearGradient(0, 0, 0, 257);
  g.addColorStop(0, "#091438");
  g.addColorStop(0.34, "#192d6d");
  g.addColorStop(0.61, "#384a94");
  g.addColorStop(0.8, "#776d9d");
  g.addColorStop(0.93, "#b797a3");
  g.addColorStop(1, "#777293");
  c.fillStyle = g;
  c.fillRect(0, 0, W, H);
  // Very sparse dithering across the gradient, below the contrast of the stars.
  for (let i = 0; i < 10500; i++)
    box(
      c,
      rand() * W,
      rand() * 240,
      1,
      1,
      rand() > 0.47 ? "#c6c3fa09" : "#0c1f3d0b",
    );
  for (let i = 0; i < 113; i++) {
    const y = rand() ** 1.22 * 176;
    box(
      c,
      rand() * W,
      y,
      1,
      1,
      ["#717fa5", "#7789b8", "#96a4c3", "#b4b7c8"][Math.floor(rand() * 4)],
    );
  }
  bloom(c, 483, 88, 67, "175,183,249", 0.15);
  bloom(c, 483, 88, 33, "219,209,229", 0.22);
  oval(c, 483, 88, 11, 11, "#c4c1d7");
  oval(c, 483, 87, 10, 10, "#ece0d1");
  oval(c, 484, 86, 8, 8, "#f4e9d9");
  box(c, 477, 91, 4, 2, "#ddd3d0");
  box(c, 488, 84, 2, 3, "#e5dad3");
  box(c, 480, 80, 3, 1, "#fff1dc");
  return el;
}
function cloudBank(seed: number) {
  const el = canvas(226, 28),
    c = ctx(el),
    r = seeded(seed);
  for (let k = 0; k < 134; k++) {
    const x = r() * 198,
      thickness = Math.sin((Math.PI * x) / 200) ** 2,
      y = 10 + 4 * Math.sin(x * 0.037) + r() * 8 * thickness;
    const w = (0.2 + thickness * 0.8) * (3 + r() * 28);
    box(
      c,
      x,
      y,
      w,
      1 + (k % 5 === 0 ? 1 : 0),
      ["#b4a5c481", "#7b82bb70", "#6e7ab389", "#a59bb87d"][k % 4],
    );
  }
  return el;
}
function trees(
  c: Ctx,
  seed: number,
  base: number,
  amplitude: number,
  colors: string[],
) {
  const r = seeded(seed);
  for (let x = -5; x < W + 12; x += 2 + Math.floor(r() * 3)) {
    const y = base + Math.sin(x * 0.021) * amplitude + Math.sin(x * 0.079) * 2;
    const height = 3 + r() * 8;
    box(c, x, y - height, 2, height + 14, colors[1]);
    for (let i = 0; i < height; i++)
      box(
        c,
        x - i * 0.35,
        y - height + i,
        2 + i * 0.72,
        2,
        colors[i % 5 === 0 ? 0 : 1],
      );
  }
}
function makeHorizon() {
  const el = canvas(W + 12, H),
    c = ctx(el),
    r = seeded(3671);
  for (const [base, gain, phase, tint] of [
    [171, 13, 0.6, "#6a6b9c"],
    [185, 13, 3.2, "#4c578b"],
    [199, 7, 1.1, "#344a79"],
  ] as const) {
    for (let x = 0; x < el.width; x++) {
      const y =
        base +
        gain * Math.sin(x * 0.014 + phase) +
        gain * 0.48 * Math.sin(x * 0.04 - phase) +
        2 * Math.sin(x * 0.097) +
        Math.sin(x * 0.15) * 1.3;
      box(c, x, y, 1, H - y, tint);
      const face = Math.sin(x * 0.028 + phase);
      if (face > 0.47)
        box(
          c,
          x,
          y + 1,
          1,
          Math.min(8, Math.round((face - 0.46) * 14)),
          "#bcc0d017",
        );
    }
  }
  // A distant working town, rooflines, water tanks and individual lit rooms.
  let x = -5;
  while (x < W + 8) {
    const base = 199 + Math.round(4 * Math.sin(x * 0.027));
    const h =
      6 + Math.floor((0.5 + 0.5 * Math.cos(x * 0.025 + 1)) * (8 + r() * 19));
    const w = 5 + Math.floor(r() * 12),
      y = base - h;
    box(c, x, y, w, h + 11, "#34436b");
    box(c, x, y, w, 1, "#626482");
    box(c, x + w - 3, y + 1, 3, h, "#303d64");
    if (r() > 0.57) {
      box(c, x + 2, y - 2, 4, 2, "#38486c");
      box(c, x + 3, y - 5, 1, 3, "#515778");
    } else if (w > 11) {
      for (let k = 1; k < 5; k++)
        box(c, x + k, y - 5 + k, w - 2 * k, 2, "#39466d");
    }
    for (let wy = y + 4; wy < base - 1; wy += 4)
      for (let wx = x + 2; wx < x + w - 1; wx += 4) {
        if (r() > 0.67)
          box(
            c,
            wx,
            wy,
            1 + (r() > 0.65 ? 1 : 0),
            1,
            r() > 0.65 ? "#d2a684" : "#8d8b9d",
          );
      }
    x += w + 1 + Math.floor(r() * 4);
  }
  // A dark water tank and the factory vents break up the town's roofline.
  box(c, 108, 168, 16, 7, "#344365");
  box(c, 106, 167, 20, 2, "#4e587b");
  box(c, 109, 165, 14, 2, "#505979");
  box(c, 110, 175, 2, 13, "#374566");
  box(c, 121, 175, 2, 13, "#374566");
  line(c, 111, 176, 121, 186, "#485374");
  line(c, 121, 176, 111, 186, "#485374");
  for (const [bx, by] of [
    [369, 164],
    [375, 170],
    [381, 174],
  ]) {
    box(c, bx, by, 3, 19, "#4a5073");
    box(c, bx, by, 4, 2, "#76738e");
    for (let k = 0; k < 5; k++)
      box(c, bx + 2 + k * 3, by - 2 - k, 4 + k, 1, "#b0a2b327");
  }
  // Five bays of a distant masonry viaduct remain open to the hills behind it.
  const bridgeY = 202;
  box(c, 32, bridgeY, 214, 4, "#354567");
  for (let bx = 33; bx < 243; bx += 24) {
    box(c, bx, bridgeY + 3, 4, 15, "#394867");
    for (let k = 0; k < 11; k++) {
      const depth = Math.round(
        7 - Math.sqrt(Math.max(0, 49 - (Math.min(k, 7) - 7) ** 2)),
      );
      box(c, bx + 4 + k, bridgeY + 4, 1, depth, "#394867");
      box(c, bx + 23 - k, bridgeY + 4, 1, depth, "#394867");
    }
    box(c, bx, bridgeY - 2, 1, 2, "#566488");
  }
  box(c, 31, bridgeY - 1, 215, 1, "#727693");
  trees(c, 942, 216, 3, ["#3f5276", "#293c60"]);
  for (const px of [86, 294, 376, 623]) {
    box(c, px, 185, 2, 39, "#3d4a6c");
    box(c, px - 5, 188, 12, 1, "#444f71");
    box(c, px - 4, 186, 2, 2, "#70778d");
    box(c, px + 4, 186, 2, 2, "#70778d");
  }
  for (let xx = 86; xx < 376; xx++) {
    const start = xx < 294 ? 86 : 294,
      end = xx < 294 ? 294 : 376;
    const t = (xx - start) / (end - start);
    box(c, xx, 188 + 6 * 4 * t * (1 - t), 1, 1, "#38486d");
  }
  return el;
}
function makeGround() {
  const el = canvas(),
    c = ctx(el),
    r = seeded(4321);
  const g = c.createLinearGradient(0, 214, 0, H);
  g.addColorStop(0, "#304471");
  g.addColorStop(0.28, "#283c67");
  g.addColorStop(0.72, "#1c2f54");
  g.addColorStop(1, "#101f3c");
  c.fillStyle = g;
  c.fillRect(0, 215, W, H - 215);
  for (let i = 0; i < 2900; i++) {
    const x = r() * W,
      y = 216 + r() * (H - 216);
    box(
      c,
      x,
      y,
      r() > 0.75 ? 3 : 1,
      1,
      ["#384c71", "#1c2c4b", "#26395a", "#435477", "#293b62"][i % 5],
    );
  }
  // Low drainage verges and longitudinal ballast shoulders model each bed in relief.
  for (let lane = 0; lane < 3; lane++) {
    for (let x = 0; x < W; x++) {
      if (lane !== 1 && x >= rail.junction) break;
      const y = Math.round(railY(lane, x));
      box(c, x, y - 9, 1, 15, "#304267");
      box(c, x, y + 4, 1, 3, "#1b2a48");
      if (r() > 0.46) box(c, x, y + 5 + r() * 3, 2, 1, "#455272");
      if (r() > 0.61) box(c, x, y - 10 - r() * 2, 2, 1, "#536183");
    }
  }
  // Both visible rail heads and all four wheel contacts sample railY().
  for (let lane = 0; lane < 3; lane++) {
    for (let x = 0; x < W; x++) {
      if (lane !== 1 && x >= rail.junction) break;
      const y = Math.round(railY(lane, x));
      if (x % 7 <= 2) {
        box(c, x, y - 6, 1, 10, "#625b6b");
        box(c, x, y + 2, 1, 2, "#423d52");
      }
      box(c, x, y - 4, 1, 2, "#14223f");
      box(c, x, y - 4, 1, 1, "#808ba9");
      box(c, x, y, 1, 2, "#37445d");
      box(c, x, y, 1, 1, "#b5b7cb");
      if (x % 21 === 2) box(c, x, y + 1, 2, 1, "#79839b");
    }
  }
  // A small trackside mechanical point lever, with no illuminated path.
  box(c, 419, 269, 13, 2, "#131e32");
  box(c, 422, 267, 7, 2, "#687185");
  box(c, 426, 264, 2, 3, "#394459");
  for (let x = 3; x < W; x += 24) {
    const y = 220 + Math.sin(x * 0.03) * 2;
    box(c, x, y, 1, 4, "#667083");
    box(c, x - 1, y, 3, 1, "#9291a0");
  }
  return el;
}
function makeStation() {
  const el = canvas(),
    c = ctx(el),
    r = seeded(733);
  // Vaulted line-side entrance, brick face and an overhanging signal cabin.
  const dark = "#172439",
    edge = "#19263d";
  box(c, portal, 217, 94, 51, dark);
  box(c, portal - 8, 221, 17, 37, "#0b162a");
  box(c, portal + 9, 222, 85, 37, "#333951");
  for (let y = 225; y < 260; y += 4)
    for (let x = portal + 10 + (y % 8 ? 3 : 0); x < W; x += 9) {
      box(c, x, y, 7, 1, r() > 0.5 ? "#485069" : "#40455b");
    }
  box(c, portal - 13, 212, 110, 5, edge);
  box(c, portal - 15, 211, 109, 2, "#778097");
  box(c, portal - 11, 217, 106, 3, "#435171");
  box(c, portal + 4, 219, 3, 40, "#6c6f7e");
  box(c, portal + 7, 220, 2, 39, "#242d42");
  const left = 526,
    top = 151;
  box(c, left, top, 70, 58, "#1b2944");
  box(c, left + 3, top + 7, 65, 48, "#444859");
  for (let y = top + 3; y < 208; y += 4) {
    box(c, left + 1, y, 67, 1, "#717083");
    box(c, left + 43, y + 1, 25, 1, "#484e65");
  }
  for (let x = left + 5; x < left + 68; x += 9) {
    box(c, x, top + 4, 7, 14, "#332c36");
    box(c, x + 1, top + 5, 5, 11, x % 2 ? "#d7ae80" : "#b58b68");
    box(c, x + 2, top + 6, 4, 2, "#f1ca92");
    box(c, x + 3, top + 5, 1, 11, "#9c8073");
    box(c, x + 1, top + 12, 5, 1, "#836f68");
  }
  box(c, left - 3, top + 19, 76, 3, "#16243e");
  box(c, left - 2, top + 18, 74, 1, "#aaa1a1");
  box(c, left + 44, top + 25, 19, 17, "#253048");
  box(c, left + 46, top + 27, 6, 12, "#c49468");
  box(c, left + 55, top + 27, 6, 12, "#a77c62");
  box(c, left + 48, top + 27, 1, 12, "#735c55");
  box(c, left + 45, top + 41, 18, 1, "#8c8489");
  box(c, left - 6, 207, 84, 5, edge);
  box(c, left - 7, 206, 86, 2, "#9d95a0");
  for (let x = left - 6; x < left + 80; x += 7) box(c, x, 199, 1, 8, edge);
  box(c, left - 7, 198, 85, 1, "#b2a1a2");
  box(c, left - 7, 200, 85, 1, "#4c5068");
  // Stepped slate roof, zinc ridge, flue, aerial and telegraph finials.
  for (let y = 0; y < 13; y++) {
    const e = y * 1.34;
    box(
      c,
      left + 9 - e,
      top - 13 + y,
      50 + 2 * e,
      1,
      ["#59617a", "#414f6d", "#37455f", "#505b75"][y % 4],
    );
  }
  box(c, left - 10, top, 88, 3, edge);
  box(c, left - 9, top - 1, 86, 1, "#9690a0");
  box(c, left + 7, top - 14, 55, 2, "#8b889a");
  box(c, left + 15, top - 21, 6, 9, "#34445c");
  box(c, left + 14, top - 22, 8, 2, "#9a8790");
  box(c, left + 43, top - 35, 1, 22, "#8b8b9c");
  box(c, left + 40, top - 30, 8, 1, "#9b939c");
  box(c, left + 41, top - 33, 5, 1, "#9b939c");
  box(c, left + 61, top - 18, 2, 6, "#334560");
  // A steel staircase rises out of the approach on the far side of the building.
  for (let i = 0; i < 18; i++) {
    box(c, 597 + i * 2, 208 + i, 4, 2, "#657085");
    box(c, 597 + i * 2, 210 + i, 2, 5, "#233148");
  }
  line(c, 598, 200, 635, 219, "#8990a3");
  for (let i = 0; i < 6; i++) box(c, 599 + i * 6, 201 + i * 3, 1, 7, "#49536c");
  const s = signalTile;
  box(c, s.x - 2, s.y - 2, s.size + 4, s.size + 4, "#08172f");
  box(c, s.x - 1, s.y - 1, s.size + 2, s.size + 2, "#687cbc");
  box(c, s.x, s.y, s.size, s.size, "#294de0");
  box(c, 592, 174, 2, 32, "#9b8b8d");
  box(c, 594, 176, 1, 27, "#222d49");
  box(c, 589, 199, 6, 1, "#747387");
  for (const px of [532, 540, 585]) {
    box(c, px, 192, 4, 3, "#484c5c");
    box(c, px + 1, 192, 2, 1, "#b1a092");
  }
  return el;
}
function bush(c: Ctx, x: number, y: number, size: number, r: () => number) {
  const shade = ["#243b53", "#192e45", "#18283f", "#101d32"];
  for (let i = 0; i < 42; i++) {
    const a = r() * Math.PI,
      dist = r(),
      sx = x + Math.cos(a) * size * dist * 1.7,
      sy = y - Math.sin(a) * size * dist;
    const n = 2 + Math.floor(r() * 4);
    oval(c, sx, sy, n + 1, n, shade[0]);
    oval(c, sx, sy + 1, n + 1, n, shade[1 + (i % 3)]);
    if (i % 5 === 0) box(c, sx - 2, sy - n, 2, 1, "#475269");
  }
}
function makeForeground() {
  const el = canvas(),
    c = ctx(el),
    r = seeded(953);
  for (let x = -7; x < W + 10; x += 12 + r() * 10) {
    const y = 351 + 5 * Math.sin(x * 0.038);
    bush(c, x, y, 10 + r() * 9, r);
    box(c, x - 12, y + 2, 30, 28, "#102039");
  }
  for (const [x, y, s] of [
    [5, 304, 13],
    [92, 321, 7],
    [180, 326, 10],
    [319, 310, 7],
    [512, 295, 8],
    [631, 293, 17],
    [71, 335, 8],
  ])
    bush(c, x, y, s, r);
  for (let i = 0; i < 87; i++) {
    const x = r() * W,
      y = 344 + r() * 16;
    line(c, x, y, x - 2, y - 3 - r() * 5, "#283950");
  }
  return el;
}

const trainSizes = [84, 89, 95];
const trainColors = [
  ["#763d46", "#aa514d", "#c77c68", "#e1ad88"],
  ["#314154", "#56687a", "#8290a0", "#b3bfca"],
  ["#234b75", "#326f9e", "#568eb2", "#94bfd0"],
];
function makeCar(lane: number, logo: HTMLImageElement) {
  const width = trainSizes[lane],
    height = 29,
    el = canvas(width, height),
    c = ctx(el),
    col = trainColors[lane],
    r = seeded(173 + lane);
  // The vertical body shell is separate from the sprung trucks.
  box(c, 2, 8, width - 4, 16, "#162438");
  box(c, 4, 5, width - 10, 20, col[1]);
  box(c, 6, 3, width - 17, 2, col[0]);
  box(c, 10, 2, width - 25, 1, col[3]);
  box(c, 4, 6, width - 14, 2, col[2]);
  box(c, width - 10, 6, 5, 3, col[0]);
  box(c, width - 6, 9, 3, 5, col[1]);
  box(c, 3, 8, width - 6, 3, col[0]);
  box(c, 4, 12, width - 7, 9, col[1]);
  box(c, width - 5, 13, 3, 8, col[2]);
  box(c, 2, 20, width - 4, 2, col[3]);
  box(c, 3, 22, width - 5, 2, col[0]);
  box(c, 1, 24, width - 2, 2, "#162237");
  box(c, 0, 23, 4, 2, "#828491");
  box(c, width - 4, 23, 4, 2, "#858795");
  for (const x of [7, 15, width - 31, width - 23]) {
    box(c, x, 9, 7, 9, "#232f42");
    box(c, x + 1, 10, 5, 6, "#bc9983");
    box(c, x + 1, 10, 4, 3, "#e6c6a0");
    box(c, x + 4, 10, 1, 5, "#8b7c7c");
  }
  box(c, width - 13, 9, 7, 9, "#1e3047");
  box(c, width - 12, 10, 5, 6, "#7da2b3");
  box(c, width - 12, 10, 2, 4, "#c2c6c0");
  const panelX = 26;
  box(c, panelX - 1, 6, 25, 17, col[0]);
  box(c, panelX, 6, 23, 16, "#c6c9c7");
  box(c, panelX + 1, 7, 21, 14, "#e5e7df");
  c.drawImage(logo, panelX + 4, 7, 15, 13);
  for (const dx of [1, 21]) {
    box(c, panelX + dx, 7, 1, 1, "#9b9e9f");
    box(c, panelX + dx, 20, 1, 1, "#a4a5a0");
  }
  for (const dx of [width - 36, width - 15]) {
    box(c, dx, 8, 1, 14, col[0]);
    box(c, dx + 1, 8, 1, 12, col[2]);
    box(c, dx - 2, 16, 2, 1, "#bbc1bd");
  }
  box(c, width - 8, 18, 5, 1, col[3]);
  box(c, 12, 25, width - 25, 2, "#243147");
  for (let x = 5; x < width - 5; x += 5) {
    box(c, x, 23, 1, 1, col[2]);
    if (r() > 0.65) box(c, x, 4, 3, 1, "#b8abb064");
  }
  box(c, 8, 1, 12, 2, "#566579");
  box(c, 10, 0, 8, 1, "#9b9cab");
  box(c, width - 30, 1, 12, 2, "#485469");
  box(c, width - 28, 0, 8, 1, "#a0a0ac");
  return el;
}
export function makeYard(logos: HTMLImageElement[]) {
  return {
    sky: makeSky(),
    horizon: makeHorizon(),
    ground: makeGround(),
    station: makeStation(),
    foreground: makeForeground(),
    clouds: [cloudBank(17), cloudBank(99), cloudBank(38)],
    cars: logos.map((logo, i) => makeCar(i, logo)),
  };
}
export type YardArt = ReturnType<typeof makeYard>;
export function paintCar(
  c: Ctx,
  art: YardArt,
  lane: number,
  nose: number,
  frame: number,
) {
  const sprite = art.cars[lane],
    w = sprite.width,
    left = Math.round(nose - w);
  const axles = [left + 11, left + 19, left + w - 21, left + w - 13];
  const rearY = railY(lane, axles[0]),
    frontY = railY(lane, axles[3]);
  // The shell only banks partway. Each axle and its suspension independently
  // seat on the rounded steel pixel that was actually painted at its x.
  const middle = (frontY + rearY) / 2;
  const deck = (x: number) =>
    middle +
    (frontY - rearY) * 0.63 * ((x - axles[0]) / (axles[3] - axles[0]) - 0.5);
  for (const x of axles) {
    const contact = Math.round(railY(lane, x)),
      top = Math.round(deck(x)) - 8;
    box(c, x - 3, top, 6, Math.max(3, contact - top - 3), "#1b2536");
    oval(c, x, contact - 4, 4, 4, "#10192a");
    box(c, x - 2, contact - 6, 4, 1, "#687489");
    box(c, x - 2, contact - 2, 4, 1, "#596578");
    box(c, x, contact - 4, 1, 1, "#a7a1a0");
    const phase = (frame * 0.066 + x) * 1.2;
    box(
      c,
      x + Math.cos(phase) * 1.5,
      contact - 4 + Math.sin(phase) * 1.5,
      1,
      1,
      "#748093",
    );
  }
  for (let i = 0; i < w; i++) {
    const x = left + i,
      y = Math.round(deck(x)) - 32;
    c.drawImage(sprite, i, 0, 1, sprite.height, x, y, 1, sprite.height);
    if (i < 7 || i > w - 11) continue;
    let light = 0;
    for (const lamp of lampPosts) {
      const dx = (x - lamp.x) / 18,
        dy = (y - (lamp.foot - lamp.height)) / 24;
      light += Math.exp(-0.5 * (dx * dx + dy * dy)) * 0.88;
    }
    if (light > 0.015) {
      c.fillStyle = "rgba(255,195,120," + Math.min(0.72, light) + ")";
      c.fillRect(x, y + 3, 1, 2);
    }
  }
  const headY = Math.round(deck(nose - 4)) - 15;
  c.save();
  c.globalCompositeOperation = "screen";
  bloom(c, nose - 2, headY, 11, "255,186,106", 0.47);
  for (let i = 1; i < 17; i++)
    box(
      c,
      nose + i,
      headY + (i > 9 ? 1 : 0),
      1,
      1,
      "rgba(255,198,134," + 0.16 * (1 - i / 17) + ")",
    );
  c.restore();
  box(c, nose - 4, headY - 1, 3, 2, "#ffedbd");
  box(c, nose - 3, headY - 1, 2, 1, "#fff4d5");
}
export { box, bloom, line };
