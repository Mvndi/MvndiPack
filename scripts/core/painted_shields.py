#!/usr/bin/env python3
import json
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
COLS = 32
MAX_ROWS = 64
BACKING = 0.01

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


def grid(width, height):
    cols = COLS
    rows = round(cols * height / width)
    if rows > MAX_ROWS:
        rows = MAX_ROWS
        cols = round(rows * width / height)
    return cols, rows


def generate(shape, spec, mask_dir):
    plain_path = MODELS / (spec["model"] + ".json")
    plain = json.loads(plain_path.read_text(encoding="utf-8"))
    blocking = json.loads((MODELS / (spec["model"] + "_blocking.json")).read_text(encoding="utf-8"))
    faces = front_faces(plain)
    x0 = min(f["x0"] for f in faces)
    y0 = min(f["y0"] for f in faces)
    x1 = max(f["x1"] for f in faces)
    y1 = max(f["y1"] for f in faces)
    for _ in range(4):
        cols, rows = grid(x1 - x0, y1 - y0)
        cell_w = (x1 - x0) / cols
        cell_h = (y1 - y0) / rows

        def bounds(col, row):
            return x0 + col * cell_w, x0 + (col + 1) * cell_w, y1 - (row + 1) * cell_h, y1 - row * cell_h

        covered = [[sum(face_coverage(f, *bounds(col, row)) for f in faces) > 0.5 * cell_w * cell_h
                    for col in range(cols)] for row in range(rows)]
        keep = [[covered[r][c] and covered[r][cols - 1 - c] for c in range(cols)] for r in range(rows)]
        used_rows = [r for r in range(rows) if any(keep[r])]
        used_cols = [c for c in range(cols) if any(keep[r][c] for r in range(rows))]
        if len(used_rows) == rows and len(used_cols) == cols:
            break
        x0, x1 = x0 + used_cols[0] * cell_w, x0 + (used_cols[-1] + 1) * cell_w
        y0, y1 = y1 - (used_rows[-1] + 1) * cell_h, y1 - used_rows[0] * cell_h
    else:
        raise SystemExit(f"{shape}: the paint grid would not settle")
    spec["cols"], spec["rows"] = cols, rows

    painted = {id(f["element"]) for f in faces}
    elements = []
    for e in plain["elements"]:
        copy = json.loads(json.dumps(e))
        if id(e) in painted:
            if copy["to"][2] - copy["from"][2] > 2 * BACKING:
                copy["to"][2] = round(copy["to"][2] - BACKING, 4)
            else:
                copy["faces"].pop("south", None)
        if copy["faces"]:
            elements.append(copy)
    pixels = 0
    mask = []
    for row in range(rows):
        line = ""
        for col in range(cols):
            cx0, cx1, cy0, cy1 = bounds(col, row)
            if not keep[row][col]:
                line += "."
                continue
            line += "#"
            for f in faces:
                px0, px1 = max(cx0, f["x0"]), min(cx1, f["x1"])
                py0, py1 = max(cy0, f["y0"]), min(cy1, f["y1"])
                if px1 - px0 < 1e-6 or py1 - py0 < 1e-6:
                    continue
                if any(g["z"] > f["z"] and g["x0"] <= px0 and px1 <= g["x1"] and g["y0"] <= py0 and py1 <= g["y1"]
                       for g in faces):
                    continue
                elements.append({
                    "from": [round(px0, 4), round(py0, 4), f["z"]],
                    "to": [round(px1, 4), round(py1, 4), f["z"]],
                    "faces": {"south": {"uv": [0, 0, 16, 16], "texture": "#paint", "tintindex": row * cols + col}},
                })
            pixels += 1
        mask.append(line)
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
    print(f"{shape}: {cols}x{rows} grid, {pixels} pixels, threshold {spec['threshold']}"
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
