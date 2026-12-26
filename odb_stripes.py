"""
odb_stripes.py: connect the IHP SG13CMOS5L SRAM macro's Metal4 power columns
to the tile's Metal4 power grid, touching the macro only at its edges.

Runs in LibreLane as Project.ExtendPowerStripes (librelane_plugin_sram_pdn.py),
right after OpenROAD.GeneratePDN.

Macro facts this relies on (RM_IHPSG13_1P_512x16_c2_bm_bist LEF, Metal4):
  VSS!       20 columns, full height: reach both macro edges
  VDD!       16 columns in the periphery (signal-pin edge only) + 4 full height
  VDDARRAY!  16 columns over the array (the edge opposite the signal pins only)
  Between a periphery VDD! column and the VDDARRAY! column at the same x there
  is a Metal4 obstruction. A straight stripe across it shorts to the macro
  (PSM-0043), so nothing is drawn inside the macro outline.

What it draws (all Metal4, nothing inside the macro):
  Signal-pin edge (world top with orientation FS):
    every grid stripe that comes down onto the macro is trimmed, extended to a
    short horizontal jog just outside the macro, and joined by a stub to the
    nearest column of its own net (VPWR -> VDD!, VGND -> VSS!).
  Opposite edge (world bottom with FS):
    one horizontal VPWR bar in the channel below the macro, a stub from every
    VPWR column that reaches that edge (VDDARRAY! and the 4 full-height VDD!),
    and the bar runs right to the first VPWR stripe past the macro. VGND
    stripes the bar would cross are cut back above it.
Every new shape is checked against the other net's shapes and the macro's
other-net pin columns with a clearance; any conflict stops the step.

Ports: pdngen makes every stripe a VPWR/VGND port. Stripes over the macro
start above it, and the Tiny Tapeout precheck rejects a power port that starts
more than 10 um from the bottom edge, so their port shapes are removed (the
metal stays). Each net keeps its full-height stripes as ports.
"""

import sys

import odb
from reader import click_odb, click

PIN_NET = {"VDD!": "power", "VDDARRAY!": "power", "VSS!": "ground"}


def norm(x0, y0, x1, y1):
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def overlaps(a, b, s=0):
    return a[0] < b[2] + s and b[0] < a[2] + s and a[1] < b[3] + s and b[1] < a[3] + s


def subtract(r, z):
    """r minus z, as up to four rectangles."""
    if not overlaps(r, z):
        return [r]
    out = []
    if r[1] < z[1]:
        out.append((r[0], r[1], r[2], z[1]))
    if r[3] > z[3]:
        out.append((r[0], z[3], r[2], r[3]))
    y0, y1 = max(r[1], z[1]), min(r[3], z[3])
    if r[0] < z[0]:
        out.append((r[0], y0, z[0], y1))
    if r[2] > z[2]:
        out.append((z[2], y0, r[2], y1))
    return [p for p in out if p[2] > p[0] and p[3] > p[1]]


def to_world(r, bb, orient):
    """Macro-local rectangle (LEF origin 0 0) to chip coordinates."""
    x0, y0, x1, y1 = r
    if orient == "R0":
        return norm(bb[0] + x0, bb[1] + y0, bb[0] + x1, bb[1] + y1)
    if orient == "MX":  # DEF FS
        return norm(bb[0] + x0, bb[3] - y0, bb[0] + x1, bb[3] - y1)
    if orient == "MY":  # DEF FN
        return norm(bb[2] - x0, bb[1] + y0, bb[2] - x1, bb[1] + y1)
    if orient == "R180":  # DEF S
        return norm(bb[2] - x0, bb[3] - y0, bb[2] - x1, bb[3] - y1)
    sys.exit(f"[ERROR] ExtendPowerStripes: macro orientation {orient} not supported")


def destroy_sbox(sb):
    fn = getattr(odb.dbSBox, "destroy", None) or getattr(odb, "dbSBox_destroy", None)
    if fn is None:
        sys.exit("[ERROR] ExtendPowerStripes: this OpenDB has no dbSBox destroy")
    fn(sb)


@click.command()
@click.option("--macro-prefix", default="RM_IHPSG13", show_default=True)
@click.option("--layer", "layer_name", default="Metal4", show_default=True)
@click.option("--power-net", default="VPWR", show_default=True)
@click.option("--ground-net", default="VGND", show_default=True)
@click.option("--gap", type=float, default=2.0, show_default=True,
              help="um between a macro edge and the jog or bar")
@click.option("--width", type=float, default=2.1, show_default=True,
              help="um width of the jogs and the bottom bar")
@click.option("--spacing", type=float, default=1.0, show_default=True,
              help="um clearance from shapes of the other net")
@click.option("--search", type=float, default=60.0, show_default=True,
              help="um above the macro in which stripe ends are looked for")
@click.option("--pin-bottom", type=float, default=10.0, show_default=True,
              help="um: a power port must start this close to the bottom edge "
                   "(Tiny Tapeout precheck)")
@click_odb
def main(reader, macro_prefix, layer_name, power_net, ground_net, gap, width,
         spacing, search, pin_bottom):
    block = reader.block
    tech = reader.db.getTech()
    dbu = tech.getDbUnitsPerMicron()

    def um(v):
        return int(round(v * dbu))

    def fmt(r):
        return "(%.3f, %.3f)-(%.3f, %.3f)" % tuple(v / dbu for v in r)

    layer = tech.findLayer(layer_name)
    gap, width, spacing, search = um(gap), um(width), um(spacing), um(search)
    net = {"power": block.findNet(power_net), "ground": block.findNet(ground_net)}
    for k, n in net.items():
        if n is None:
            sys.exit(f"[ERROR] ExtendPowerStripes: {k} net not found")
    other = {"power": "ground", "ground": "power"}

    # ------------------------------------------------------------ the macro
    insts = [i for i in block.getInsts()
             if i.getMaster().getName().startswith(macro_prefix)]
    if len(insts) != 1:
        sys.exit(f"[ERROR] ExtendPowerStripes: expected one {macro_prefix}* macro, "
                 f"found {len(insts)}")
    inst = insts[0]
    b = inst.getBBox()
    bb = (b.xMin(), b.yMin(), b.xMax(), b.yMax())
    orient = inst.getOrient()
    print(f"[INFO] macro {inst.getName()} {orient} at {fmt(bb)}")

    cols = {"power": [], "ground": []}  # all Metal4 power-pin shapes, world
    for mt in inst.getMaster().getMTerms():
        kind = PIN_NET.get(mt.getName())
        if kind is None:
            continue
        for mp in mt.getMPins():
            for g in mp.getGeometry():
                gl = g.getTechLayer()
                if gl is None or gl.getName() != layer_name:
                    continue
                r = to_world((g.xMin(), g.yMin(), g.xMax(), g.yMax()), bb, orient)
                if not (bb[0] <= r[0] and r[2] <= bb[2] and bb[1] <= r[1] and r[3] <= bb[3]):
                    sys.exit(f"[ERROR] ExtendPowerStripes: pin shape {fmt(r)} outside macro")
                cols[kind].append(r)
    top = {k: [c for c in v if c[3] == bb[3]] for k, v in cols.items()}
    bot = {k: [c for c in v if c[1] == bb[1]] for k, v in cols.items()}
    for k in ("power", "ground"):
        print(f"[INFO] {k}: {len(cols[k])} columns, {len(top[k])} at top edge, "
              f"{len(bot[k])} at bottom edge")
    if not top["power"] or not top["ground"] or not bot["power"]:
        sys.exit("[ERROR] ExtendPowerStripes: column layout does not match this script "
                 "(needs power and ground at the top edge, power at the bottom edge)")

    die = block.getDieArea()
    core = block.getCoreArea()

    # ------------------------------------------- read the grid's Metal4 and vias
    shapes = {"power": [], "ground": []}   # Metal4 rectangles after edits
    vias = {"power": [], "ground": []}     # (sbox, bbox)
    for k in ("power", "ground"):
        for sw in net[k].getSWires():
            for sb in sw.getWires():
                r = (sb.xMin(), sb.yMin(), sb.xMax(), sb.yMax())
                if sb.isVia():
                    vias[k].append((sb, r))
                elif sb.getTechLayer() is not None and sb.getTechLayer().getName() == layer_name:
                    shapes[k].append((sb, r))

    to_destroy = []
    new = {"power": [], "ground": []}

    def clear(kinds, zone):
        """Remove Metal4 and vias of these nets inside zone; keep the rest."""
        for k in kinds:
            kept = []
            for sb, r in shapes[k]:
                if sb is not None and overlaps(r, zone):
                    to_destroy.append(sb)
                    for p in subtract(r, zone):
                        if min(p[2] - p[0], p[3] - p[1]) < width // 2:
                            print(f"[WARNING] dropped sliver {fmt(p)} on {k}")
                            continue
                        kept.append((None, p))
                elif sb is None and overlaps(r, zone):
                    kept += [(None, p) for p in subtract(r, zone)
                             if min(p[2] - p[0], p[3] - p[1]) >= width // 2]
                else:
                    kept.append((sb, r))
            shapes[k] = kept
            vkept = []
            for sb, r in vias[k]:
                if overlaps(r, zone):
                    to_destroy.append(sb)
                else:
                    vkept.append((sb, r))
            vias[k] = vkept

    # 1. nothing of either net over the macro, below it, or in the jog band
    zone = (bb[0] - spacing, die.yMin(), bb[2] + spacing, bb[3] + gap)
    clear(("power", "ground"), zone)

    # ------------------------------------------- signal-pin edge: jogs + stubs
    j0, j1 = bb[3] + gap, bb[3] + gap + width
    ends = {}  # (kind, x0, x1) -> lowest y of the stripe
    for k in ("power", "ground"):
        for _, r in shapes[k]:
            vertical = (r[3] - r[1]) > (r[2] - r[0])
            if (vertical and r[2] > zone[0] and r[0] < zone[2]
                    and zone[3] <= r[1] <= bb[3] + search):
                key = (k, r[0], r[2])
                ends[key] = min(ends.get(key, r[1]), r[1])
    if not any(k == "power" for k, _, _ in ends) or not any(k == "ground" for k, _, _ in ends):
        sys.exit("[ERROR] ExtendPowerStripes: no grid stripes found above the macro")

    planned = {"power": [], "ground": []}
    for (k, x0, x1), y in ends.items():
        planned[k].append((x0, j0, x1, y))   # stripe extension down to the jog

    def blockers(k):
        o = other[k]
        return [r for _, r in shapes[o]] + planned[o] + new[o] + cols[o]

    landed = {"power": 0, "ground": 0}
    for (k, x0, x1), y in sorted(ends.items(), key=lambda e: e[0][1]):
        cx = (x0 + x1) / 2
        for c in sorted(top[k], key=lambda c: abs((c[0] + c[2]) / 2 - cx)):
            jog = (min(x0, c[0]), j0, max(x1, c[2]), j1)
            stub = (c[0], bb[3], c[2], j1)
            ext = (x0, j0, x1, y)
            cand = [jog, stub] + ([ext] if y > j0 else [])
            if not any(overlaps(s, o, spacing) for s in cand for o in blockers(k)):
                new[k] += cand
                landed[k] += 1
                print(f"[INFO] {k} stripe x {x0/dbu:.3f}-{x1/dbu:.3f} -> column "
                      f"x {c[0]/dbu:.3f}-{c[2]/dbu:.3f}")
                break
        else:
            # The stripe stays in the grid, ending above the macro; it just
            # does not feed a column. Drop its planned extension.
            planned[k].remove((x0, j0, x1, y))
            print(f"[WARNING] {k} stripe x {x0/dbu:.3f}-{x1/dbu:.3f}: no clear column, "
                  f"left ending above the macro")
    for k in ("power", "ground"):
        if landed[k] == 0:
            sys.exit(f"[ERROR] ExtendPowerStripes: no {k} stripe could reach a column "
                     f"at the signal-pin edge")

    # ----------------------------------------- opposite edge: VPWR bar + stubs
    b0, b1 = bb[1] - gap - width, bb[1] - gap
    if b0 < core.yMin():
        sys.exit(f"[ERROR] ExtendPowerStripes: no room for the bar below the macro "
                 f"(needs y >= {core.yMin()/dbu:.3f}, bar at {b0/dbu:.3f}); "
                 f"move the macro up")
    targets = [r for _, r in shapes["power"]
               if (r[3] - r[1]) > (r[2] - r[0]) and r[0] >= bb[2] + spacing
               and r[1] <= b0 and r[3] >= b1]
    if not targets:
        sys.exit("[ERROR] ExtendPowerStripes: no VPWR stripe to the right of the macro "
                 "reaches the bar")
    t = min(targets, key=lambda r: r[0])
    left = min(c[0] for c in bot["power"])
    bar = (left, b0, t[2], b1)
    # cut back every VGND shape the bar would touch, from the die bottom up
    clear(("ground",), (bar[0] - spacing, die.yMin(), bar[2] + spacing, b1 + spacing))
    cand = [bar] + [(c[0], b0, c[2], bb[1]) for c in bot["power"]]
    for s in cand:
        for o in blockers("power"):
            if overlaps(s, o, spacing):
                sys.exit(f"[ERROR] ExtendPowerStripes: bottom shape {fmt(s)} too close "
                         f"to ground shape {fmt(o)}")
    new["power"] += cand
    print(f"[INFO] VPWR bar {fmt(bar)} to stripe x {t[0]/dbu:.3f}-{t[2]/dbu:.3f}, "
          f"{len(bot['power'])} column stubs")

    # ----------------------------------------------------- top-level ports
    # pdngen turns every stripe into a VPWR/VGND port. The stripes over the
    # macro now start above it, and the Tiny Tapeout precheck needs every
    # power port to start within pin_bottom of the bottom edge. Those stripes
    # stay as power metal; only their port shapes are removed. Each net keeps
    # its full-height stripes as ports.
    # Works shape by shape: one port (dbBPin) may hold several shapes.
    limit = die.yMin() + um(pin_bottom)
    bpin_destroy = (getattr(odb.dbBPin, "destroy", None)
                    or getattr(odb, "dbBPin_destroy", None))
    for k in ("power", "ground"):
        name = net[k].getName()
        bterm = block.findBTerm(name)
        if bterm is None:
            sys.exit(f"[ERROR] ExtendPowerStripes: no {name} port")
        bpins = list(bterm.getBPins())
        allb = []  # (bpin, layer, rect, status)
        for bp in bpins:
            for bx in bp.getBoxes():
                allb.append((bp, bx.getTechLayer(),
                             (bx.xMin(), bx.yMin(), bx.xMax(), bx.yMax()),
                             bp.getPlacementStatus()))
        print(f"[INFO] {name}: {len(bpins)} port objects, {len(allb)} port shapes")
        for _, ly, r, _ in allb:
            print(f"[INFO]   {name} port shape {fmt(r)} on "
                  f"{ly.getName() if ly else '?'}")
        keep = [b for b in allb if not (overlaps(b[2], zone) or b[2][1] > limit)]
        drop = [b for b in allb if b not in keep]
        if not keep:
            sys.exit(f"[ERROR] ExtendPowerStripes: no {name} port shape starts within "
                     f"{pin_bottom} um of the bottom edge outside the macro (see the "
                     f"port shapes listed above)")
        if drop:
            if bpin_destroy is None:
                sys.exit("[ERROR] ExtendPowerStripes: this OpenDB has no dbBPin destroy")
            # rebuild the net's ports: one port per kept shape
            for bp in bpins:
                bpin_destroy(bp)
            for _, ly, r, st in keep:
                nbp = odb.dbBPin_create(bterm)
                odb.dbBox_create(nbp, ly, r[0], r[1], r[2], r[3])
                nbp.setPlacementStatus(st)
            for _, _, r, _ in drop:
                print(f"[INFO] {name}: port shape {fmt(r)} removed "
                      f"(stripe kept as power metal)")
        print(f"[INFO] {name}: {len(keep)} port shapes kept, {len(drop)} removed")

    # ---------------------------------------------------------------- write
    for sb in to_destroy:
        destroy_sbox(sb)
    for k in ("power", "ground"):
        sw = odb.dbSWire_create(net[k], "ROUTED")
        rebuilt = [r for sb, r in shapes[k] if sb is None]
        for r in rebuilt + new[k]:
            odb.dbSBox_create(sw, layer, r[0], r[1], r[2], r[3], "STRIPE")
        print(f"[INFO] {k}: {len(rebuilt)} trimmed pieces, {len(new[k])} new shapes")


if __name__ == "__main__":
    main()
