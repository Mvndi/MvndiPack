#!/usr/bin/env python3
import bisect
import json
import math
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "core" / "assets"
MODELS = ROOT / "mvndicraft" / "models"
TEXTURES = ROOT / "mvndicraft" / "textures"
SHIELD_ITEM = ROOT / "minecraft" / "items" / "shield.json"

SHAPES = {
    "heater": {"model": "shields/heater/plain", "threshold": 1000},
    "kite": {"model": "shields/kite/plain", "threshold": 1001},
    "oval": {"model": "shields/oval/plain", "threshold": 1002},
    "pavise": {"model": "shields/pavise/plain", "threshold": 1003},
    "round": {"model": "shields/round/plain", "threshold": 1004},
    "saracen": {"model": "shields/saracen/plain", "threshold": 1005},
    "long_heater": {"model": "shields/long_heater/plain", "threshold": 1006},
    "berber": {"model": "shields/berber/plain", "threshold": 1007},
    "great_pavise": {"model": "shields/great_pavise/plain", "threshold": 1008},
}
MAX_COLS = 32
MAX_ROWS = 64
BACKING = 0.01
EPSILON = 1e-6

PIXEL_TEXTURE = "mvndicraft:shields/painted/white"


def read_png_alpha(path):
    data = path.read_bytes()
    pos = 8
    idat = b""
    trns = b""
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, colour = struct.unpack(">IIBB", chunk[:10])
        elif kind == b"tRNS":
            trns = chunk
        elif kind == b"IDAT":
            idat += chunk
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    bits = depth * channels
    stride = (width * bits + 7) // 8
    bpp = max(1, bits // 8)
    raw = zlib.decompress(idat)
    rows = []
    prev = bytearray(stride)
    for y in range(height):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 0xFF
            elif f == 2:
                line[i] = (line[i] + b) & 0xFF
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 0xFF
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        prev = line
        alpha = []
        for x in range(width):
            if colour == 3:
                bit = x * depth
                index = (line[bit // 8] >> (8 - depth - bit % 8)) & ((1 << depth) - 1)
                alpha.append(trns[index] if index < len(trns) else 255)
            elif colour == 6:
                alpha.append(line[x * 4 + 3])
            elif colour == 4:
                alpha.append(line[x * 2 + 1])
            else:
                alpha.append(255)
        rows.append(alpha)
    return rows


def coverage(alpha, x0, x1, y0, y1):
    tex_h, tex_w = len(alpha), len(alpha[0])
    opaque = total = 0.0
    for y in range(max(0, int(y0)), min(tex_h, -int(-y1 // 1))):
        wy = min(y1, y + 1) - max(y0, y)
        if wy <= 0:
            continue
        for x in range(max(0, int(x0)), min(tex_w, -int(-x1 // 1))):
            wx = min(x1, x + 1) - max(x0, x)
            if wx <= 0:
                continue
            total += wx * wy
            if alpha[y][x] >= 128:
                opaque += wx * wy
    return opaque / total if total else 0.0


def texture_path(ref, textures):
    while ref.startswith("#"):
        ref = textures[ref[1:]]
    namespace, name = ref.split(":", 1) if ":" in ref else ("minecraft", ref)
    return ROOT / namespace / "textures" / (name + ".png")


def write_white_texture():
    path = TEXTURES / "shields" / "painted" / "white.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    size = 16
    raw = b"".join(b"\x00" + b"\xff\xff\xff\xff" * size for _ in range(size))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    path.write_bytes(png)


def front_faces(plain):
    flat = [e for e in plain["elements"] if "south" in e["faces"] and not e.get("rotation", {}).get("angle")]
    main = max(flat, key=lambda e: (e["to"][0] - e["from"][0]) * (e["to"][1] - e["from"][1]))
    texture = main["faces"]["south"]["texture"]
    faces = []
    for e in flat:
        face = e["faces"]["south"]
        if face["texture"] != texture or e["to"][2] < main["from"][2]:
            continue
        u0, v0, u1, v1 = face["uv"]
        alpha = read_png_alpha(texture_path(face["texture"], plain["textures"]))
        faces.append({"element": e, "x0": e["from"][0], "y0": e["from"][1], "x1": e["to"][0], "y1": e["to"][1],
                      "z": e["to"][2], "uv": (u0, v0, u1, v1), "alpha": alpha})
    return faces


def face_coverage(f, x0, x1, y0, y1):
    ax0, ax1 = max(x0, f["x0"]), min(x1, f["x1"])
    ay0, ay1 = max(y0, f["y0"]), min(y1, f["y1"])
    if ax1 <= ax0 or ay1 <= ay0:
        return 0.0
    alpha = f["alpha"]
    tex_h, tex_w = len(alpha), len(alpha[0])
    u0, v0, u1, v1 = f["uv"]
    w, h = f["x1"] - f["x0"], f["y1"] - f["y0"]
    ua = (u0 + (ax0 - f["x0"]) / w * (u1 - u0)) / 16 * tex_w
    ub = (u0 + (ax1 - f["x0"]) / w * (u1 - u0)) / 16 * tex_w
    va = (v0 + (f["y1"] - ay1) / h * (v1 - v0)) / 16 * tex_h
    vb = (v0 + (f["y1"] - ay0) / h * (v1 - v0)) / 16 * tex_h
    return coverage(alpha, min(ua, ub), max(ua, ub), min(va, vb), max(va, vb)) * (ax1 - ax0) * (ay1 - ay0)


def lattice(start, length, uv_a, uv_b, texels, lo, hi, split):
    step = length / (abs(uv_b - uv_a) / 16 * texels) / split
    edge = uv_a / 16 * texels * split * (1 if uv_b > uv_a else -1)
    phase = (-edge) % 1.0
    first = math.floor((lo - start) / step - phase + EPSILON)
    last = math.ceil((hi - start) / step - phase - EPSILON)
    return [start + (n + phase) * step for n in range(first, last + 1)]


def texel_lattices(f, split):
    u0, v0, u1, v1 = f["uv"]
    tex_h, tex_w = len(f["alpha"]), len(f["alpha"][0])
    xs = lattice(f["x0"], f["x1"] - f["x0"], u0, u1, tex_w, f["x0"], f["x1"], split)
    ys = lattice(-f["y1"], f["y1"] - f["y0"], v0, v1, tex_h, -f["y1"], -f["y0"], split)
    xs = sorted({min(max(x, f["x0"]), f["x1"]) for x in xs})
    ys = sorted({min(max(-y, f["y0"]), f["y1"]) for y in ys}, reverse=True)
    return xs, ys


def texel_size(f):
    u0, v0, u1, v1 = f["uv"]
    tex_w = len(f["alpha"][0])
    return (f["x1"] - f["x0"]) / (abs(u1 - u0) / 16 * tex_w)


def pieces(faces, xs, ys):
    cell_w = (xs[-1] - xs[0]) / (len(xs) - 1)
    found = []
    for f in faces:
        split = max(1, round(texel_size(f) / cell_w))
        fxs, fys = texel_lattices(f, split)
        for j in range(len(fys) - 1):
            py1, py0 = fys[j], fys[j + 1]
            if py1 - py0 < EPSILON:
                continue
            for i in range(len(fxs) - 1):
                px0, px1 = fxs[i], fxs[i + 1]
                if px1 - px0 < EPSILON:
                    continue
                if face_coverage(f, px0, px1, py0, py1) <= 0.5 * (px1 - px0) * (py1 - py0):
                    continue
                if any(g["z"] > f["z"] and g["x0"] <= px0 and px1 <= g["x1"] and g["y0"] <= py0 and py1 <= g["y1"]
                       for g in faces):
                    continue
                mx, my = (px0 + px1) / 2, (py0 + py1) / 2
                col = bisect.bisect_right(xs, mx) - 1
                row = len(ys) - 1 - bisect.bisect_left(ys[::-1], my)
                if not (0 <= col < len(xs) - 1 and 0 <= row < len(ys) - 1):
                    continue
                found.append((col, row, f, px0, px1, py0, py1))
    return found


def grid(faces):
    main = max(faces, key=lambda f: (f["x1"] - f["x0"]) * (f["y1"] - f["y0"]))
    u0, v0, u1, v1 = main["uv"]
    tex_h, tex_w = len(main["alpha"]), len(main["alpha"][0])
    lo_x, hi_x = min(f["x0"] for f in faces), max(f["x1"] for f in faces)
    lo_y, hi_y = min(f["y0"] for f in faces), max(f["y1"] for f in faces)
    best = None
    for split in range(1, 9):
        xs = lattice(main["x0"], main["x1"] - main["x0"], u0, u1, tex_w, lo_x - 1, hi_x + 1, split)
        ys = lattice(-main["y1"], main["y1"] - main["y0"], v0, v1, tex_h, -hi_y - 1, -lo_y + 1, split)
        ys = [-y for y in ys]
        found = pieces(faces, xs, ys)
        if not found:
            continue
        cols = sorted({p[0] for p in found})
        rows = sorted({p[1] for p in found})
        xs, ys = xs[cols[0]:cols[-1] + 2], ys[rows[0]:rows[-1] + 2]
        if len(xs) - 1 > MAX_COLS or len(ys) - 1 > MAX_ROWS:
            break
        best = (xs, ys, [(c - cols[0], r - rows[0], *rest) for c, r, *rest in found])
    if best is None:
        raise SystemExit("no paint grid fits")
    return best


def cell_at(xs, ys, cells, x, y):
    col = min(max(bisect.bisect_right(xs, x) - 1, 0), len(xs) - 2)
    row = min(max(len(ys) - 1 - bisect.bisect_left(ys[::-1], y), 0), len(ys) - 2)
    if (col, row) in cells:
        return col, row
    return min(cells, key=lambda c: ((xs[c[0]] + xs[c[0] + 1]) / 2 - x) ** 2 + ((ys[c[1]] + ys[c[1] + 1]) / 2 - y) ** 2)


def paint_face(side, col, row, cols):
    return {side: {"uv": [0, 0, 16, 16], "texture": "#paint", "tintindex": row * cols + col}}


def raised_sides(faces, xs, ys, cells, cols):
    main = max(faces, key=lambda f: (f["x1"] - f["x0"]) * (f["y1"] - f["y0"]))
    covered = {}
    added = []
    for f in faces:
        e = f["element"]
        if f is main or e["from"][2] < main["z"] - 0.05:
            continue
        texture = e["faces"]["south"]["texture"]
        z0, z1 = e["from"][2], f["z"]
        sides = [side for side in ("east", "west", "up", "down")
                 if side in e["faces"] and e["faces"][side]["texture"] == texture]
        covered[id(e)] = sides
        for side in sides:
            vertical = side in ("east", "west")
            edge = {"east": f["x1"], "west": f["x0"], "up": f["y1"], "down": f["y0"]}[side]
            inward = {"east": -EPSILON, "west": EPSILON, "up": -EPSILON, "down": EPSILON}[side]
            if vertical:
                spans = [(max(f["y0"], ys[r + 1]), min(f["y1"], ys[r])) for r in range(len(ys) - 1)]
            else:
                spans = [(max(f["x0"], xs[c]), min(f["x1"], xs[c + 1])) for c in range(len(xs) - 1)]
            for a, b in spans:
                if b - a < EPSILON:
                    continue
                mid = (a + b) / 2
                col, row = cell_at(xs, ys, cells, edge + inward, mid) if vertical else cell_at(xs, ys, cells, mid, edge + inward)
                if vertical:
                    start, end = [edge, a, z0], [edge, b, z1]
                else:
                    start, end = [a, edge, z0], [b, edge, z1]
                added.append({"from": [round(v, 4) for v in start], "to": [round(v, 4) for v in end],
                              "faces": paint_face(side, col, row, cols)})
    return covered, added


def tilted_caps(plain, faces, xs, ys, cells, cols):
    texture = faces[0]["element"]["faces"]["south"]["texture"]
    lo_x, hi_x = min(f["x0"] for f in faces), max(f["x1"] for f in faces)
    replaced = set()
    added = []
    for e in plain["elements"]:
        rotation = e.get("rotation", {})
        if not rotation.get("angle") or rotation.get("axis") != "x" or not e["faces"]:
            continue
        if any(face["texture"] != texture for face in e["faces"].values()):
            continue
        x0, x1 = e["from"][0], e["to"][0]
        if x0 < lo_x or x1 > hi_x:
            continue
        oy = rotation["origin"][1]
        cy = (e["from"][1] + e["to"][1]) / 2
        y = oy + (cy - oy) * math.cos(math.radians(rotation["angle"]))
        replaced.add(id(e))
        for c in range(len(xs) - 1):
            a, b = max(x0, xs[c]), min(x1, xs[c + 1])
            if b - a < EPSILON:
                continue
            col, row = cell_at(xs, ys, cells, (a + b) / 2, y)
            strip = {}
            for side in e["faces"]:
                if side == "west" and a > x0 + EPSILON or side == "east" and b < x1 - EPSILON:
                    continue
                strip.update(paint_face(side, col, row, cols))
            added.append({"from": [round(a, 4), e["from"][1], e["from"][2]], "to": [round(b, 4), e["to"][1], e["to"][2]],
                          "rotation": rotation, "faces": strip})
    return replaced, added


def generate(shape, spec, mask_dir):
    plain_path = MODELS / (spec["model"] + ".json")
    plain = json.loads(plain_path.read_text(encoding="utf-8"))
    blocking = json.loads((MODELS / (spec["model"] + "_blocking.json")).read_text(encoding="utf-8"))
    faces = front_faces(plain)
    xs, ys, found = grid(faces)
    cols, rows = len(xs) - 1, len(ys) - 1
    spec["cols"], spec["rows"] = cols, rows

    cells = {}
    for col, row, f, *_ in found:
        cells.setdefault((col, row), []).append(f)
    covered, sides = raised_sides(faces, xs, ys, cells, cols)
    replaced, caps = tilted_caps(plain, faces, xs, ys, cells, cols)

    painted = {id(f["element"]) for f in faces}
    elements = []
    for e in plain["elements"]:
        if id(e) in replaced:
            continue
        copy = json.loads(json.dumps(e))
        for side in covered.get(id(e), ()):
            copy["faces"].pop(side, None)
        if id(e) in painted:
            if copy["to"][2] - copy["from"][2] > 2 * BACKING:
                copy["to"][2] = round(copy["to"][2] - BACKING, 4)
            else:
                copy["faces"].pop("south", None)
        if copy["faces"]:
            elements.append(copy)
    elements.extend(sides)
    elements.extend(caps)
    for col, row, f, px0, px1, py0, py1 in found:
        elements.append({
            "from": [round(px0, 4), round(py0, 4), f["z"]],
            "to": [round(px1, 4), round(py1, 4), f["z"]],
            "faces": {"south": {"uv": [0, 0, 16, 16], "texture": "#paint", "tintindex": row * cols + col}},
        })
    pixels = len(cells)
    mask = ["".join("#" if (col, row) in cells else "." for col in range(cols)) for row in range(rows)]
    if mask_dir is not None:
        mask_dir.mkdir(parents=True, exist_ok=True)
        (mask_dir / f"{shape}.mask").write_text("\n".join(mask) + "\n", encoding="utf-8")

    textures = dict(plain["textures"])
    textures["paint"] = PIXEL_TEXTURE
    model = {"textures": textures, "elements": elements}
    for key in ("gui_light", "display"):
        if key in plain:
            model[key] = plain[key]
    out = MODELS / "shields" / "painted"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{shape}.json").write_text(json.dumps(model, separators=(",", ":")), encoding="utf-8")
    painted_blocking = {"parent": f"mvndicraft:shields/painted/{shape}", "display": blocking.get("display", {})}
    (out / f"{shape}_blocking.json").write_text(json.dumps(painted_blocking, indent=2), encoding="utf-8")
    symmetric = all(line == line[::-1] for line in mask)
    print(f"{shape}: {cols}x{rows} grid, {pixels} pixels, {len(found)} paint pieces, {len(sides)} raised sides, "
          f"{len(caps)} tilted strips, threshold {spec['threshold']}"
          + ("" if symmetric else " (outline not left-right symmetric)"))
    if not all(c == "#" or c == "." for c in "".join(mask)) or pixels == 0:
        raise SystemExit(f"{shape}: empty or broken mask")
    return cols * rows


def tints(count):
    return [{"type": "minecraft:custom_model_data", "index": i, "default": 16777215} for i in range(count)]


def main():
    mask_dir = Path(sys.argv[sys.argv.index("--masks") + 1]) if "--masks" in sys.argv else None
    write_white_texture()
    item_text = SHIELD_ITEM.read_bytes().decode("utf-8")
    crlf = "\r\n" in item_text
    item = json.loads(item_text)
    entries = item["model"]["entries"]
    thresholds = {spec["threshold"] for spec in SHAPES.values()}
    entries[:] = [e for e in entries if e["threshold"] not in thresholds]
    for shape, spec in SHAPES.items():
        count = generate(shape, spec, mask_dir)
        entries.append({
            "threshold": spec["threshold"],
            "model": {
                "type": "minecraft:condition",
                "property": "minecraft:using_item",
                "on_false": {"type": "minecraft:model", "model": f"mvndicraft:shields/painted/{shape}",
                             "tints": f"@@TINTS{count}@@"},
                "on_true": {"type": "minecraft:model", "model": f"mvndicraft:shields/painted/{shape}_blocking",
                            "tints": f"@@TINTS{count}@@"},
            },
        })
    entries.sort(key=lambda e: e["threshold"])
    text = json.dumps(item, indent=4)
    for spec in SHAPES.values():
        count = spec["cols"] * spec["rows"]
        text = text.replace(f'"@@TINTS{count}@@"', json.dumps(tints(count), separators=(",", ":")))
    if crlf:
        text = text.replace("\n", "\r\n")
    SHIELD_ITEM.write_text(text, encoding="utf-8", newline="")


if __name__ == "__main__":
    main()
