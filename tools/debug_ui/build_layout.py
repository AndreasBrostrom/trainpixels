#!/usr/bin/env python3
"""
Convert the track plan spreadsheet (Spårplan.xlsx) into layout.json for the debug web UI.

Only the Python standard library is used, so this runs anywhere (also on the Pi).

What is read from the workbook:
  * Drawing lines (black)            -> rails
  * Text boxes with black numbers    -> TRACK LED string index, placed on the rail
  * Text boxes with blue (00B0F0)    -> UTIL LED string index, placed at the signal
  * Other text boxes                 -> station names
  * Red rectangles / green ellipses  -> fixtures (buffer stops / status lamp)
  * Grid cells D..AU, rows 4..32     -> signal letters / arrows ("F", "A", "<", ">", ...)
  * "Scheman" table                  -> named LED groups (routes and util groups)
  * Lamp tables (BI.., BV.., CG..)   -> fixture inventory with grid X/Y and colour

Usage:
  python3 tools/debug_ui/build_layout.py [path/to/Spårplan.xlsx] [-o tools/debug_ui/layout.json]
"""
import argparse
import json
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))

NS = {
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
UTIL_TEXT_COLOR = "00B0F0"

# Plan grid: column D is X=1, row 4 is Y=1 (as labelled in the sheet).
GRID_FIRST_COL = 4      # D (1-based)
GRID_LAST_COL = 47      # AU
GRID_FIRST_ROW = 4
GRID_LAST_ROW = 32
# Every plan column / row in the sheet has the same size (default width 3.14, height 15pt)
COL_EMU = 209550
ROW_EMU = 190500

# Fixes for drawing mistakes, keyed by shape name in the workbook.
#   "util"   -> number is a util LED even though its text is not blue
#   "track"  -> number is a track LED even though its text is blue
#   "ignore" -> leftover shape, skip it
SHAPE_OVERRIDES = {
    "textruta 204": "util",    # "10" at Valbo: util LED 10 (missing blue colour, track 10 is in Gävle)
    "textruta 211": "ignore",  # "23" hidden under util label 27 at Utnora (track 23 is in Gävle)
}

# Station names that changed since the sheet was drawn
TEXT_RENAMES = {
    "UTNORA": "BRYNÄS",
}

# Station names drawn large on the board
MAJOR_STATIONS = {"GÄVLE"}

# Util LEDs light a signal letter, the status lamp or a track-end marker (the red rectangles in
# the sheet). Each util number box is matched to the nearest free one of those; where the box sits
# ambiguously between two letters, the letter is fixed here as plan cell (X, Y), checked against
# the real board.
UTIL_TARGET_OVERRIDES = {
    2: (6, 8),   # Brynäs "V" (white)
    3: (7, 8),   # Brynäs "1" (green)
}
UTIL_MATCH_MAX = 2.0    # plan cells

# Lamp inventory tables: (number, X, Y, label, colour) column letters
LAMP_TABLES = [
    ("BI", "BJ", "BK", "BM", "BO"),
    ("BV", "BW", "BX", "BZ", "CB"),
    ("CG", "CH", "CI", "CK", "CM"),
]


def col_to_num(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch) - 64)
    return n


def split_ref(ref: str):
    m = re.match(r"([A-Z]+)(\d+)", ref)
    return col_to_num(m.group(1)), int(m.group(2))


def read_cells(zf: zipfile.ZipFile, sheet_path: str) -> dict:
    shared = []
    if "xl/sharedStrings.xml" in zf.namelist():
        sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
        for si in sroot.findall("s:si", NS):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["s"])))
    cells = {}
    root = ET.fromstring(zf.read(sheet_path))
    for c in root.iter("{%s}c" % NS["s"]):
        v = c.find("s:v", NS)
        t = c.get("t")
        if t == "inlineStr":
            val = "".join(x.text or "" for x in c.iter("{%s}t" % NS["s"]))
        elif v is None:
            continue
        elif t == "s":
            val = shared[int(v.text)]
        else:
            txt = v.text
            try:
                f = float(txt)
                val = int(f) if f.is_integer() else f
            except ValueError:
                val = txt
        cells[split_ref(c.get("r"))] = val
    return cells


def first_sheet_paths(zf):
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    first = wb.find("s:sheets/s:sheet", NS)
    rid = first.get("{%s}id" % NS["r"])
    target = next(r.get("Target") for r in rels if r.get("Id") == rid)
    sheet_path = "xl/" + target.lstrip("/").replace("xl/", "", 1) if not target.startswith("xl/") else target
    sheet_path = os.path.normpath(sheet_path).replace("\\", "/")
    drawing_path, drawing_rels = None, {}
    srels = os.path.join(os.path.dirname(sheet_path), "_rels", os.path.basename(sheet_path) + ".rels").replace("\\", "/")
    if srels in zf.namelist():
        for r in ET.fromstring(zf.read(srels)):
            if r.get("Type", "").endswith("/drawing"):
                drawing_path = os.path.normpath(os.path.join(os.path.dirname(sheet_path), r.get("Target"))).replace("\\", "/")
    if drawing_path:
        drels = os.path.join(os.path.dirname(drawing_path), "_rels", os.path.basename(drawing_path) + ".rels").replace("\\", "/")
        if drels in zf.namelist():
            for r in ET.fromstring(zf.read(drels)):
                drawing_rels[r.get("Id")] = r.get("Target")
    return first.get("name"), sheet_path, drawing_path, drawing_rels


def parse_drawing(zf, drawing_path, drawing_rels):
    root = ET.fromstring(zf.read(drawing_path))
    shapes = []
    for anchor in root:
        # Excel places shapes by their cell anchor; the cached a:xfrm can be stale.
        frm, to = anchor.find("xdr:from", NS), anchor.find("xdr:to", NS)

        def anchor_pos(node):
            return (int(node.find("xdr:col", NS).text) * COL_EMU + int(node.find("xdr:colOff", NS).text),
                    int(node.find("xdr:row", NS).text) * ROW_EMU + int(node.find("xdr:rowOff", NS).text))
        for el in anchor:
            tag = el.tag.split("}")[1]
            if tag not in ("sp", "cxnSp"):
                continue
            xfrm = el.find("./xdr:spPr/a:xfrm", NS)
            if xfrm is None:
                continue
            off, ext = xfrm.find("a:off", NS), xfrm.find("a:ext", NS)
            x, y = int(off.get("x")), int(off.get("y"))
            cx, cy = int(ext.get("cx")), int(ext.get("cy"))
            if frm is not None:
                x, y = anchor_pos(frm)
                if to is not None:
                    x2, y2 = anchor_pos(to)
                    cx, cy = x2 - x, y2 - y
            geom = el.find(".//a:prstGeom", NS)
            nv = el.find(".//xdr:cNvPr", NS)
            hl = nv.find("a:hlinkClick", NS) if nv is not None else None
            fill = el.find("./xdr:spPr/a:solidFill/a:srgbClr", NS)
            ln = el.find("./xdr:spPr/a:ln", NS)
            txt = "".join(t.text or "" for t in el.findall(".//a:t", NS)).strip()
            tcol = el.find(".//xdr:txBody//a:rPr/a:solidFill/a:srgbClr", NS)
            shapes.append({
                "tag": tag,
                "name": nv.get("name") if nv is not None else "",
                "geom": geom.get("prst") if geom is not None else "",
                "x": x, "y": y, "cx": cx, "cy": cy,
                "flipH": xfrm.get("flipH") == "1",
                "flipV": xfrm.get("flipV") == "1",
                "fill": fill.get("val") if fill is not None else None,
                "line_w": int(ln.get("w")) if ln is not None and ln.get("w") else None,
                "text": txt,
                "text_color": tcol.get("val") if tcol is not None else None,
                "link": drawing_rels.get(hl.get("{%s}id" % NS["r"])) if hl is not None else None,
            })
    return shapes


def _project(r, x, y):
    dx, dy = r["x2"] - r["x1"], r["y2"] - r["y1"]
    l2 = dx * dx + dy * dy or 1
    t = max(0.0, min(1.0, ((x - r["x1"]) * dx + (y - r["y1"]) * dy) / l2))
    qx, qy = r["x1"] + t * dx, r["y1"] + t * dy
    return ((qx - x) ** 2 + (qy - y) ** 2) ** 0.5, qx, qy


def _rail_y_at(r, x):
    lo, hi = sorted((r["x1"], r["x2"]))
    if not (lo - 0.05 <= x <= hi + 0.05) or hi - lo < 1e-6:
        return None
    t = (x - r["x1"]) / (r["x2"] - r["x1"])
    return r["y1"] + t * (r["y2"] - r["y1"])


def snap_track_leds(track_leds, rails, warnings, below_max=1.05, max_dist=1.5, min_gap=0.6):
    """Move each track LED from its number box onto the rail it labels.

    In the sheet a track LED number is written just above its rail (in Gävle there is one label
    per rail, stacked). So: take the first rail directly below the label; if there is none close,
    take the nearest rail. Clashes are reported. The box centre is kept as label_x/label_y.
    """
    for led in track_leds:
        led.pop("_w", None)
        led.pop("_h", None)
        x, y = led["x"], led["y"]
        below = [(ry - y, x, ry) for r in rails if (ry := _rail_y_at(r, x)) is not None and 0 <= ry - y <= below_max]
        if below:
            _, qx, qy = min(below)
        else:
            d, qx, qy = min((_project(r, x, y) for r in rails), default=(None, x, y))
            if d is None or d > max_dist:
                warnings.append(f"track LED {led['index']}: no rail near its number box, drawn at the box")
                continue
        led["label_x"], led["label_y"] = x, y
        led["x"], led["y"] = round(qx, 3), round(qy, 3)

    def clashes(led):
        return [o for o in track_leds if o is not led and abs(o["x"] - led["x"]) < min_gap and abs(o["y"] - led["y"]) < min_gap]

    def alternative(led):
        """Nearest rail point to the label that does not clash with another LED."""
        if "label_x" not in led:
            return None
        lx, ly = led["label_x"], led["label_y"]
        for d, qx, qy in sorted(_project(r, lx, ly) for r in rails):
            if d > below_max:
                return None
            if abs(qx - led["x"]) < min_gap and abs(qy - led["y"]) < min_gap:
                continue
            if not any(abs(o["x"] - qx) < min_gap and abs(o["y"] - qy) < min_gap for o in track_leds if o is not led):
                return d, qx, qy
        return None

    # Two labels can point at the same rail (a label squeezed between rails): move the one that
    # has another free rail next to it.
    for led in track_leds:
        for other in clashes(led):
            moves = [(alt[0], m, alt) for m in (led, other) if (alt := alternative(m))]
            if moves:
                _, m, (_, qx, qy) = min(moves, key=lambda t: t[0])
                m["x"], m["y"] = round(qx, 3), round(qy, 3)
            else:
                warnings.append(f"track LEDs {led['index']} and {other['index']} overlap on the plan")


def assign_util_targets(util_leds, cell_labels, fixtures, warnings):
    """Give each util LED the thing it lights on the board.

    Adds "target" to every util LED: {"kind": "letter", "cell": i} (index into cell_labels),
    {"kind": "fixture", "fixture": i} (index into fixtures) or nothing when no match is found.
    Pairs are taken closest first so two LEDs never share a target.
    """
    targets = [("letter", i, c["x"], c["y"]) for i, c in enumerate(cell_labels)]
    targets += [("fixture", i, f["x"], f["y"]) for i, f in enumerate(fixtures)]
    taken, done = set(), set()
    by_index = {led["index"]: led for led in util_leds}
    for idx, (cx, cy) in UTIL_TARGET_OVERRIDES.items():
        hit = next((t for t in targets if t[0] == "letter" and (t[2], t[3]) == (cx, cy)), None)
        if idx in by_index and hit:
            by_index[idx]["target"] = {"kind": "letter", "cell": hit[1]}
            taken.add(hit[:2])
            done.add(idx)
    pairs = sorted(
        (((led["x"] - t[2]) ** 2 + (led["y"] - t[3]) ** 2) ** 0.5, led["index"], t)
        for led in util_leds if led["index"] not in done
        for t in targets
    )
    for d, idx, t in pairs:
        if d > UTIL_MATCH_MAX or idx in done or t[:2] in taken:
            continue
        by_index[idx]["target"] = {"kind": t[0], "cell" if t[0] == "letter" else "fixture": t[1]}
        taken.add(t[:2])
        done.add(idx)
    for led in util_leds:
        if led["index"] not in done:
            warnings.append(f"util LED {led['index']}: no letter or marker near its number box")


def build(xlsx_path: str) -> dict:
    with zipfile.ZipFile(xlsx_path) as zf:
        sheet_name, sheet_path, drawing_path, drawing_rels = first_sheet_paths(zf)
        cells = read_cells(zf, sheet_path)
        shapes = parse_drawing(zf, drawing_path, drawing_rels) if drawing_path else []

    def to_grid(x, y):
        """EMU -> fractional plan grid coordinate (X=1 / Y=1 is the centre of cell D4)."""
        gx = x / COL_EMU - (GRID_FIRST_COL - 1) + 0.5
        gy = y / ROW_EMU - (GRID_FIRST_ROW - 1) + 0.5
        return round(gx, 3), round(gy, 3)

    def inside(x, y):
        gx, gy = to_grid(x, y)
        return -1 <= gx <= GRID_LAST_COL - GRID_FIRST_COL + 2 and -2 <= gy <= GRID_LAST_ROW - GRID_FIRST_ROW + 2

    rails, track_leds, util_leds, texts, fixtures = [], [], [], [], []
    warnings = []

    for s in shapes:
        if not inside(s["x"], s["y"]):
            continue
        if s["geom"] == "line":
            x1, x2 = s["x"], s["x"] + s["cx"]
            y1, y2 = s["y"], s["y"] + s["cy"]
            if s["flipH"]:
                x1, x2 = x2, x1
            if s["flipV"]:
                y1, y2 = y2, y1
            p1, p2 = to_grid(x1, y1), to_grid(x2, y2)
            rails.append({"x1": p1[0], "y1": p1[1], "x2": p2[0], "y2": p2[1],
                          "thin": not s["line_w"] or s["line_w"] < 30000})
            continue
        cxm, cym = to_grid(s["x"] + s["cx"] / 2, s["y"] + s["cy"] / 2)
        override = SHAPE_OVERRIDES.get(s["name"])
        if override:
            warnings.append(f"override: '{s['name']}' ({s['text'] or s['geom']}) treated as {override}")
        if override == "ignore":
            continue
        if s["text"]:
            if re.fullmatch(r"\d+", s["text"]):
                entry = {"index": int(s["text"]), "x": cxm, "y": cym, "shape": s["name"],
                         "_w": s["cx"] / COL_EMU, "_h": s["cy"] / ROW_EMU}
                is_util = (s["text_color"] or "").upper() == UTIL_TEXT_COLOR
                if override in ("util", "track"):
                    is_util = override == "util"
                (util_leds if is_util else track_leds).append(entry)
            else:
                name = TEXT_RENAMES.get(s["text"], s["text"])
                texts.append({"text": name, "x": cxm, "y": cym, "major": name in MAJOR_STATIONS})
            continue
        if s["fill"]:
            link_row = None
            if s["link"]:
                m = re.search(r"!([A-Z]+)(\d+)$", s["link"])
                if m:
                    link_row = (col_to_num(m.group(1)), int(m.group(2)))
            fixtures.append({
                "kind": "status" if s["geom"] == "ellipse" else "buffer",
                "color": "#" + s["fill"], "x": cxm, "y": cym,
                "w": round(s["cx"] / COL_EMU, 3), "h": round(s["cy"] / ROW_EMU, 3),
                "lamp": cells.get(link_row) if link_row else None,
            })

    snap_track_leds(track_leds, [r for r in rails if not r["thin"]], warnings)
    for led in util_leds:
        led.pop("_w", None)
        led.pop("_h", None)

    # Signal letters / arrows typed straight into the grid cells
    cell_labels = []
    for (c, r), v in cells.items():
        if GRID_FIRST_COL <= c <= GRID_LAST_COL and GRID_FIRST_ROW <= r <= GRID_LAST_ROW and c > 3:
            cell_labels.append({"text": str(v), "x": c - GRID_FIRST_COL + 1, "y": r - GRID_FIRST_ROW + 1})

    cell_labels.sort(key=lambda l: (l["y"], l["x"]))
    assign_util_targets(util_leds, cell_labels, fixtures, warnings)

    # Lamp inventory
    lamps = []
    for ncol, xcol, ycol, lcol, ccol in LAMP_TABLES:
        n, xc, yc, lc, cc = map(col_to_num, (ncol, xcol, ycol, lcol, ccol))
        for r in range(1, 200):
            num = cells.get((n, r))
            if isinstance(num, int) and isinstance(cells.get((xc, r)), int):
                lamps.append({"number": num, "x": cells[(xc, r)], "y": cells.get((yc, r)),
                              "label": cells.get((lc, r)), "color": cells.get((ccol and cc, r))})
    lamps.sort(key=lambda l: l["number"])

    # "Scheman" groups: letter in column D, numbers from F.., description in X
    schemes = []
    header_row = next((r for (c, r), v in cells.items() if c == 4 and v == "Scheman"), None)
    if header_row:
        for r in range(header_row + 1, header_row + 60):
            letter = cells.get((4, r))
            if not isinstance(letter, str):
                continue
            leds = []
            for c in range(6, 24):
                v = cells.get((c, r))
                if isinstance(v, int):
                    leds.append(v)
            desc = cells.get((24, r), "")
            if not leds and not desc:
                continue
            is_route = bool(re.fullmatch(r"\s*[A-ZÅÄÖ]+\s*-\s*[A-ZÅÄÖ]+\s*", str(desc)))
            schemes.append({"id": letter, "name": str(desc), "string": "track" if is_route else "util", "leds": leds})

    for name, leds in (("track", track_leds), ("util", util_leds)):
        seen = {}
        for led in leds:
            seen.setdefault(led["index"], []).append(led)
        for idx, dup in sorted(seen.items()):
            if len(dup) > 1:
                warnings.append(f"{name} LED {idx} appears {len(dup)} times in the drawing")
        leds.sort(key=lambda l: (l["index"], l["x"]))

    return {
        "source": os.path.basename(xlsx_path),
        "sheet": sheet_name,
        "grid": {"width": GRID_LAST_COL - GRID_FIRST_COL + 1, "height": GRID_LAST_ROW - GRID_FIRST_ROW + 1},
        "rails": rails,
        "track_leds": track_leds,
        "util_leds": util_leds,
        "texts": texts,
        "cell_labels": cell_labels,
        "fixtures": fixtures,
        "lamps": lamps,
        "schemes": schemes,
        "warnings": warnings,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("xlsx", nargs="?", default=os.path.join(REPO_ROOT, "Spårplan.xlsx"), help="track plan, default Spårplan.xlsx in the project root")
    ap.add_argument("-o", "--output", default=os.path.join(HERE, "layout.json"), help="default tools/debug_ui/layout.json")
    args = ap.parse_args()
    if not os.path.exists(args.xlsx):
        print(f"ERROR: spreadsheet not found: {args.xlsx}", file=sys.stderr)
        sys.exit(1)
    layout = build(args.xlsx)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(layout, f, indent=1, ensure_ascii=False)
    print(f"Wrote {args.output}")
    print(f"  rails: {len(layout['rails'])}  track LEDs: {len(layout['track_leds'])}  "
          f"util LEDs: {len(layout['util_leds'])}  fixtures: {len(layout['fixtures'])}  "
          f"lamps: {len(layout['lamps'])}  schemes: {len(layout['schemes'])}")
    for w in layout["warnings"]:
        print(f"  WARNING: {w}")


if __name__ == "__main__":
    main()
