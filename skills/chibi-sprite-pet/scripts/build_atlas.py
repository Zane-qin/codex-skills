#!/usr/bin/env python3
"""Extract 2x2 sprite sheets, normalize to 320 logical anchors, pack 4x8 256px WebP atlas + metadata.

No network calls. Pure Python (Pillow + numpy).
Anchor convention: (ox, oy) in 320x320 logical space is the point on the sprite that maps to engine (p.x, p.y).
"""
import argparse
from collections import deque
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, Path(__file__).resolve().parent)
import pose_packs as pp  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

CANVAS = pp.CANVAS
GROUND_Y = pp.GROUND_Y
CEIL_TOP = pp.CEIL_TOP
CELL = pp.CELL_PX


def run_len_2d(M, axis):
    if axis == 0:
        M = M.T
    H, W = M.shape
    Mp = np.pad(M, ((0, 0), (1, 0)), constant_values=False)
    cols = np.arange(W + 1)
    last0 = np.maximum.accumulate(np.where(Mp, 0, cols), axis=1)
    fwd = (cols - last0)[:, 1:]
    Mr = np.pad(M[:, ::-1], ((0, 0), (1, 0)), constant_values=False)
    last0r = np.maximum.accumulate(np.where(Mr, 0, cols), axis=1)
    bwd = (cols - last0r)[:, 1:][:, ::-1]
    full = np.where(M, fwd + bwd - 1, 0)
    return full.T if axis == 0 else full


def dilate_mask(m, r):
    out = m.copy()
    for _ in range(r):
        n = out.copy()
        n[1:, :] |= out[:-1, :]
        n[:-1, :] |= out[1:, :]
        n[:, 1:] |= out[:, :-1]
        n[:, :-1] |= out[:, 1:]
        out = n
    return out


def components(mask, connectivity=8):
    H, W = mask.shape
    lab = np.zeros((H, W), dtype=np.int32)
    comps = []
    cur = 0
    steps = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)) if connectivity == 8 else ((-1, 0), (1, 0), (0, -1), (0, 1))
    ys, xs = np.where(mask & (lab == 0))
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if lab[y0, x0] != 0 or not mask[y0, x0]:
            continue
        cur += 1
        q = deque([(y0, x0)])
        lab[y0, x0] = cur
        pts = []
        while q:
            cy, cx = q.popleft()
            pts.append((cy, cx))
            for dy, dx in steps:
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < H and 0 <= nx < W and mask[ny, nx] and lab[ny, nx] == 0:
                    lab[ny, nx] = cur
                    q.append((ny, nx))
        comps.append((len(pts), cur, pts))
    return lab, comps


def despeckle(alpha_arr, min_frac=0.004, min_px=18):
    small = alpha_arr[::2, ::2] > 24
    sh, sw = small.shape
    lab, comps = components(small, connectivity=8)
    if not comps:
        return alpha_arr
    max_a = max(c for c, _, _ in comps)
    kill_ids = [cid for c, cid, _ in comps if c < max(min_px, int(max_a * min_frac))]
    if kill_ids:
        kill_small = np.isin(lab, kill_ids)
        kill_full = np.repeat(np.repeat(kill_small, 2, axis=0), 2, axis=1)[:alpha_arr.shape[0], :alpha_arr.shape[1]]
        alpha_arr[kill_full] = 0
    return alpha_arr


def flood_white(rgb):
    H, W, _ = rgb.shape
    cand = (rgb.min(axis=2) > 226) & ((rgb.max(axis=2) - rgb.min(axis=2)) < 26)
    bg = np.zeros((H, W), dtype=bool)
    q = deque()
    for x in range(W):
        for y in (0, H - 1):
            if cand[y, x] and not bg[y, x]:
                bg[y, x] = True
                q.append((y, x))
    for y in range(H):
        for x in (0, W - 1):
            if cand[y, x] and not bg[y, x]:
                bg[y, x] = True
                q.append((y, x))
    while q:
        cy, cx = q.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = cy + dy, cx + dx
            if 0 <= ny < H and 0 <= nx < W and cand[ny, nx] and not bg[ny, nx]:
                bg[ny, nx] = True
                q.append((ny, nx))
    return bg, cand


def extract_cell(im, gx, gy, bg_mode='auto'):
    """Extract 1 cell from a 2x2 sheet, removing background & tiny islands. Returns (rgba_img, touches_edge)."""
    W, H = im.size
    cw, ch = W // 2, H // 2
    inset = 5
    cell = im.crop((gx * cw + inset, gy * ch + inset, (gx + 1) * cw - inset, (gy + 1) * ch - inset)).convert('RGBA')
    arr = np.array(cell)
    Hh, Ww = arr.shape[:2]
    if bg_mode == 'auto':
        amin = int(arr[:, :, 3].min())
        bg_mode = 'transparent' if amin < 200 else 'white'
    if bg_mode == 'transparent':
        a = arr[:, :, 3].astype(np.uint8)
        a = np.where(a < 18, 0, a).astype(np.uint8)
        a = despeckle(a)
    else:
        bg, cand = flood_white(arr[:, :, :3].astype(int))
        alpha = np.where(bg, 0, 255).astype(np.uint8)
        white_un = cand & (~bg)
        if white_un.any():
            _, wcomps = components(white_un, connectivity=4)
            for cnt, cid, pts in wcomps:
                if cnt < 35:
                    for py_, px_ in pts:
                        alpha[py_, px_] = 0
        alpha = despeckle(alpha)
        a = np.where(alpha < 16, 0, alpha).astype(np.uint8)
    arr[:, :, 3] = a
    out = Image.fromarray(arr)
    ys, xs = np.where(a > 24)
    if len(xs) == 0:
        raise RuntimeError('Empty cell after alpha extraction at grid (' + str(gx) + ',' + str(gy) + ') — regenerate this pack')
    bb = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    touches = bb[0] <= 2 or bb[1] <= 2 or bb[2] >= Ww - 2 or bb[3] >= Hh - 2
    return out.crop(bb), touches


def resize_cr(content, sc):
    nw = max(1, int(round(content.width * sc)))
    nh = max(1, int(round(content.height * sc)))
    cr = content.resize((nw, nh), Image.Resampling.LANCZOS)
    ca = np.asarray(cr.getchannel('A'))
    cr.putalpha(Image.fromarray(np.where(ca < 12, 0, ca).astype(np.uint8)))
    return cr


def clean_canvas_320(cnv, min_part_ratio=0.25, min_part_px=130):
    arr = np.array(cnv)
    a = arr[:, :, 3]
    for _ in range(3):
        m = a > 16
        hl = run_len_2d(m, 1)
        vl = run_len_2d(m, 0)
        # Protect thick 2D body cores; remove thin horizontal/vertical stray line & shadow streaks only.
        thick = dilate_mask((hl >= 18) & (vl >= 18), 4)
        kill_line = (~thick) & (((vl <= 14) & (hl >= 20)) | ((hl <= 14) & (vl >= 22)))
        kill_shadow = (a < 60) & (hl > 100)
        a[kill_line | kill_shadow] = 0
        arr[:, :, 3] = np.where(a < 14, 0, a)
        a = arr[:, :, 3]
    m = a > 16
    _, comps = components(m, connectivity=8)
    if comps:
        max_a = max(c for c, _, _ in comps)
        kill_mask = np.zeros_like(m)
        for c, _, pts in comps:
            if c < max(min_part_px, max_a * min_part_ratio):
                for py_, px_ in pts:
                    kill_mask[py_, px_] = True
        arr[:, :, 3][kill_mask] = 0
    return Image.fromarray(arr)


def place_ground(cr, target_x=160, ground_y=GROUND_Y):
    nw, nh = cr.size
    c = Image.new('RGBA', (CANVAS, CANVAS), (0, 0, 0, 0))
    px = int(round(target_x - nw / 2.0))
    py = int(round(ground_y - nh))
    c.alpha_composite(cr, (px, py))
    return c, {'ox': 160, 'oy': int(py + nh)}


def rightmost_point_clean(cnv):
    a = np.asarray(cnv.getchannel('A'))
    counts = (a > 110).sum(axis=0)
    cols = np.where(counts >= 3)[0]
    rx = int(cols.max()) if len(cols) else 160
    x0 = max(0, rx - 5)
    ys, _ = np.where(a[:, x0:rx + 1] > 110)
    ym = int(round(float(ys.mean()))) if len(ys) else 150
    return {'x': rx, 'y': ym}


def leftmost_point_clean(cnv):
    a = np.asarray(cnv.getchannel('A'))
    counts = (a > 110).sum(axis=0)
    cols = np.where(counts >= 3)[0]
    lx = int(cols.min()) if len(cols) else 60
    ys, _ = np.where(a[:, lx:lx + 5] > 110)
    ym = int(round(float(ys.mean()))) if len(ys) else 150
    return {'x': lx, 'y': ym}


def top_hand_point_clean(cnv):
    a = np.asarray(cnv.getchannel('A'))
    rc = (a > 110).sum(axis=1)
    rows = np.where(rc >= 14)[0]
    if not len(rows):
        return {'x': 160, 'y': 14}
    ty = int(rows[0])
    _, xs = np.where(a[ty:ty + 12, :] > 110)
    xm = int(round(float(xs.mean()))) if len(xs) else 160
    return {'x': xm, 'y': ty}


def blue_gem_point(cnv, fallback=None):
    fallback = fallback or {'x': 160, 'y': 190}
    arr = np.asarray(cnv)
    r, g, b = arr[:, :, 0].astype(int), arr[:, :, 1].astype(int), arr[:, :, 2].astype(int)
    m = (arr[:, :, 3] > 150) & (b > 175) & (b - r > 60) & (g > 130)
    ys, xs = np.where(m)
    if len(xs) > 6:
        return {'x': int(round(xs.mean())), 'y': int(round(ys.mean()))}
    return fallback


def compute_special(canvases, spec_obj):
    special = {}
    methods = {'right_hand': rightmost_point_clean, 'left_hand': leftmost_point_clean, 'top_hand': top_hand_point_clean, 'blue_gem': blue_gem_point}
    for name, spec in (spec_obj or {}).items():
        if 'x' in spec and 'y' in spec and 'pose' not in spec:
            special[name] = {'x': int(spec['x']), 'y': int(spec['y'])}
            continue
        pose = spec['pose']
        if pose not in canvases:
            raise ValueError('Special point ' + name + ' references unknown pose ' + pose)
        if 'point' in spec:
            special[name] = {'x': int(spec['point']['x']), 'y': int(spec['point']['y'])}
        else:
            mname = spec.get('method', 'right_hand')
            if mname == 'blue_gem':
                special[name] = blue_gem_point(canvases[pose], spec.get('fallback'))
            else:
                special[name] = methods[mname](canvases[pose])
    return special


def normalize_cells(raw_cells, target_h=pp.TARGET_STAND_H, wall_hand_x=64, min_part_ratio=0.25):
    """raw_cells: dict kind -> list of 4 (content_rgba_pil, touches_edge_bool) in PACK_POSES[kind] order."""
    warnings = []
    for kind, lst in raw_cells.items():
        for idx, (_, touch) in enumerate(lst):
            if touch:
                warnings.append(kind + '_' + pp.PACK_POSES[kind][idx] + ': content touches cell inset border (risk of clipping)')
    idle_h = raw_cells['emotes'][0][0].height
    if idle_h < 10:
        raise RuntimeError('idle cell height too small: ' + str(idle_h))
    S = target_h / idle_h

    canvases = {}
    anchors = {}

    def ground(pack, idx, name, allow_w=298, allow_h=278):
        content = raw_cells[pack][idx][0]
        sc = min(S, allow_w / content.width, allow_h / content.height)
        cr = resize_cr(content, sc)
        c, a = place_ground(cr)
        canvases[name] = c
        anchors[name] = a

    for pack in ('walk', 'emotes', 'actions'):
        for idx, name in enumerate(pp.PACK_POSES[pack]):
            ground(pack, idx, name)
    ground('action-a', 0, 'henshin')
    for idx, name in enumerate(pp.PACK_POSES['action-b']):
        ground('action-b', idx, name)
    for idx, name in enumerate(pp.PACK_POSES['signature']):
        ground('signature', idx, name, allow_w=306, allow_h=280)

    # Wall: left-wall hand tip aligned at X=wall_hand_x (engine mirrors ox automatically on right wall)
    max_wh = max(raw_cells['wall'][i][0].height for i in range(4))
    sc_w = min(S, 268.0 / max(1, max_wh))
    for i, name in enumerate(pp.PACK_POSES['wall']):
        cr = resize_cr(raw_cells['wall'][i][0], sc_w)
        c_tmp = Image.new('RGBA', (CANVAS, CANVAS), (0, 0, 0, 0))
        c_tmp.alpha_composite(cr, (int(round(160 - cr.width / 2)), int(round(GROUND_Y - cr.height))))
        tarr = np.array(c_tmp)
        for _ in range(2):
            m = tarr[:, :, 3] > 4
            hl = run_len_2d(m, 1)
            vl = run_len_2d(m, 0)
            tarr[:, :, 3][((hl <= 12) & (vl >= 18)) | ((vl <= 12) & (hl >= 18))] = 0
        tarr[:, :, 3] = np.where(tarr[:, :, 3] < 12, 0, tarr[:, :, 3])
        cleaned = Image.fromarray(tarr)
        ys2, xs2 = np.where(tarr[:, :, 3] > 20)
        clean_content = cleaned.crop((int(xs2.min()), int(ys2.min()), int(xs2.max()) + 1, int(ys2.max()) + 1))
        sxs = np.where((tarr[:, :, 3] > 110).any(axis=0))[0]
        hand_x_full = int(sxs.min()) if len(sxs) else int(xs2.min())
        hand_in_crop = hand_x_full - int(xs2.min())
        px = int(round(wall_hand_x - hand_in_crop))
        py = int(round(GROUND_Y - clean_content.height))
        c = Image.new('RGBA', (CANVAS, CANVAS), (0, 0, 0, 0))
        c.alpha_composite(clean_content, (px, py))
        canvases[name] = c
        anchors[name] = {'ox': int(wall_hand_x), 'oy': int(py + clean_content.height)}

    # Ceiling: top of fists at CEIL_TOP
    avg_hc = sum(raw_cells['ceiling'][i][0].height for i in range(4)) / 4.0
    sc_c = min(S * 1.15, 276.0 / max(1.0, avg_hc))
    for i, name in enumerate(pp.PACK_POSES['ceiling']):
        cr = resize_cr(raw_cells['ceiling'][i][0], sc_c)
        c = Image.new('RGBA', (CANVAS, CANVAS), (0, 0, 0, 0))
        c.alpha_composite(cr, (int(round(160 - cr.width / 2)), CEIL_TOP))
        canvases[name] = c
        anchors[name] = {'ox': 160, 'oy': int(CEIL_TOP)}

    # Air poses (action-a cells 1..3): silhouette center anchor near (160, 168)
    aw = max(raw_cells['action-a'][i][0].width for i in (1, 2, 3))
    ah = max(raw_cells['action-a'][i][0].height for i in (1, 2, 3))
    sc_a = min(S, 246.0 / max(1, aw), 206.0 / max(1, ah))
    for i in (1, 2, 3):
        name = pp.PACK_POSES['action-a'][i]
        cr = resize_cr(raw_cells['action-a'][i][0], sc_a)
        nw, nh = cr.size
        px = int(round(160 - nw / 2))
        py = int(round(168 - nh / 2))
        c = Image.new('RGBA', (CANVAS, CANVAS), (0, 0, 0, 0))
        c.alpha_composite(cr, (px, py))
        canvases[name] = c
        anchors[name] = {'ox': int(round(px + nw / 2)), 'oy': int(round(py + nh / 2))}

    for name in list(canvases.keys()):
        canvases[name] = clean_canvas_320(canvases[name], min_part_ratio=min_part_ratio)

    return canvases, anchors, warnings


def render_preview(canvases, anchors, special_by_pose, out_preview):
    S = 128
    cols_n, rows_n = 8, 4
    prev = Image.new('RGB', (cols_n * S + 40, rows_n * (S + 30) + 12), (240, 240, 242))
    d = ImageDraw.Draw(prev)
    for i, name in enumerate(pp.ATLAS_POSES):
        cell_s = canvases[name].resize((S, S), Image.Resampling.LANCZOS)
        gx, gy = i % cols_n, i // cols_n
        x0, y0 = 20 + gx * S, 10 + gy * (S + 30)
        gy_line = y0 + int(S * GROUND_Y / CANVAS)
        cy_line = y0 + int(S * CEIL_TOP / CANVAS)
        d.line([(x0, gy_line), (x0 + S, gy_line)], fill=(235, 120, 120), width=1)
        d.line([(x0, cy_line), (x0 + S, cy_line)], fill=(110, 170, 235), width=1)
        prev.paste(cell_s, (x0, y0), cell_s)
        a = anchors[name]
        ax_p = int(round(x0 + S * a['ox'] / CANVAS))
        ay_p = int(round(y0 + S * a['oy'] / CANVAS))
        d.ellipse((ax_p - 3, ay_p - 3, ax_p + 3, ay_p + 3), fill=(255, 0, 120))
        for sp in special_by_pose.get(name, []):
            sx = int(round(x0 + S * sp['x'] / CANVAS))
            sy = int(round(y0 + S * sp['y'] / CANVAS))
            d.ellipse((sx - 3, sy - 3, sx + 3, sy + 3), outline=(0, 160, 60), width=2)
        d.text((x0 + 2, y0 + S + 4), name[:19], fill=(25, 25, 25))
    Path(out_preview).parent.mkdir(parents=True, exist_ok=True)
    prev.save(out_preview)


def build_from_sheets(char_id, sheets_dir, pattern='{id}_{pack}.png', bg='auto', out_atlas=None, out_meta=None, out_preview=None, target_h=pp.TARGET_STAND_H, wall_hand_x=64, min_part_ratio=0.25, special_spec=None):
    raw_cells = {}
    pack_sizes = {}
    for kind in pp.PACK_ORDER:
        fn = pattern.format(id=char_id, pack=kind)
        p = Path(sheets_dir) / fn
        if not p.is_file():
            raise FileNotFoundError('Missing sheet for pack ' + kind + ': ' + str(p))
        lst = []
        with Image.open(p) as im:
            mode_used = bg
            if bg == 'auto':
                rgba = im.convert('RGBA')
                mode_used = 'transparent' if rgba.getchannel('A').getextrema()[0] < 200 else 'white'
            pack_sizes[kind] = [im.size[0], im.size[1], mode_used]
            for idx in range(4):
                gx, gy = idx % 2, idx // 2
                content, touch = extract_cell(im, gx, gy, bg_mode=mode_used)
                lst.append((content, touch))
        raw_cells[kind] = lst

    canvases, anchors, warnings = normalize_cells(raw_cells, target_h=target_h, wall_hand_x=wall_hand_x, min_part_ratio=min_part_ratio)
    special = compute_special(canvases, special_spec or {})
    special_by_pose = {}
    for sname, spec in (special_spec or {}).items():
        if isinstance(spec, dict) and spec.get('pose'):
            special_by_pose.setdefault(spec['pose'], []).append(special[sname])

    if out_atlas is None:
        out_atlas = str(Path(sheets_dir) / (char_id + '-atlas.webp'))
    if out_preview is None:
        out_preview = str(Path(out_atlas).with_name(Path(out_atlas).stem + '-preview.png'))
    # Pack atlas
    atlas = Image.new('RGBA', (pp.ATLAS_COLS * CELL, pp.ATLAS_ROWS * CELL), (0, 0, 0, 0))
    for idx, name in enumerate(pp.ATLAS_POSES):
        im256 = canvases[name].resize((CELL, CELL), Image.Resampling.LANCZOS)
        atlas.alpha_composite(im256, ((idx % pp.ATLAS_COLS) * CELL, (idx // pp.ATLAS_COLS) * CELL))
    Path(out_atlas).parent.mkdir(parents=True, exist_ok=True)
    atlas.save(out_atlas, format='WEBP', quality=92, method=6)
    with Image.open(out_atlas) as im_chk:
        check = im_chk.convert('RGBA')
    if check.size != (1024, 2048):
        raise RuntimeError('Unexpected packed atlas size: ' + str(check.size))
    for idx, name in enumerate(pp.ATLAS_POSES):
        c = check.crop(((idx % pp.ATLAS_COLS) * CELL, (idx // pp.ATLAS_COLS) * CELL, (idx % pp.ATLAS_COLS) * CELL + CELL, (idx // pp.ATLAS_COLS) * CELL + CELL))
        if c.getchannel('A').getbbox() is None:
            raise RuntimeError('Saved atlas cell is empty on disk: ' + name)
    render_preview(canvases, anchors, special_by_pose, out_preview)

    meta = {'id': char_id, 'anchors': anchors, 'special': special, 'poseOrder': list(pp.ATLAS_POSES), 'atlas': str(Path(out_atlas).resolve()), 'preview': str(Path(out_preview).resolve()), 'warnings': warnings, 'packs': pack_sizes}
    if out_meta:
        Path(out_meta).parent.mkdir(parents=True, exist_ok=True)
        Path(out_meta).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
        meta['metaPath'] = str(Path(out_meta).resolve())
    return meta


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--id', required=True, help='Character id matching sheet filename prefix and meta key')
    ap.add_argument('--sheets', required=True, help='Directory containing the 8 sheets')
    ap.add_argument('--pattern', default='{id}_{pack}.png', help='Filename template with {id} and {pack}')
    ap.add_argument('--bg', choices=['auto', 'transparent', 'white'], default='auto')
    ap.add_argument('--out-atlas', help='Output atlas.webp path (default <sheets>/<id>-atlas.webp)')
    ap.add_argument('--out-meta', help='Output build metadata JSON path (default <out-atlas>.json)')
    ap.add_argument('--preview', help='Output contact sheet preview PNG path')
    ap.add_argument('--target-h', type=float, default=pp.TARGET_STAND_H)
    ap.add_argument('--wall-hand-x', type=int, default=64)
    ap.add_argument('--min-part-ratio', type=float, default=0.25, help='Connected-component min ratio vs largest component (lower if detached parts disappear)')
    ap.add_argument('--special-json', help='JSON file: {name: {pose, method, fallback?} | {pose, point:{x,y}} | {x,y}} in 320-space')
    ap.add_argument('--special-preset', choices=['tiga', 'gomora'], help='Convenience preset matching Tiga beam/slash/gem or Gomora claw landmarks')
    args = ap.parse_args()

    special_spec = {}
    if args.special_json:
        special_spec.update(json.loads(Path(args.special_json).read_text(encoding='utf-8')))
    if args.special_preset == 'tiga':
        special_spec.setdefault('beamHand', {'pose': 'sig-1', 'method': 'right_hand'})
        special_spec.setdefault('chargeGem', {'pose': 'sig-0', 'method': 'blue_gem', 'fallback': {'x': 160, 'y': 190}})
        special_spec.setdefault('slashHand', {'pose': 'sig-2', 'method': 'right_hand'})
    elif args.special_preset == 'gomora':
        special_spec.setdefault('clawHand', {'pose': 'sig-1', 'method': 'right_hand'})

    out_atlas = args.out_atlas or str(Path(args.sheets) / (args.id + '-atlas.webp'))
    out_meta = args.out_meta or (out_atlas + '.json')
    meta = build_from_sheets(args.id, args.sheets, pattern=args.pattern, bg=args.bg, out_atlas=out_atlas, out_meta=out_meta, out_preview=args.preview, target_h=args.target_h, wall_hand_x=args.wall_hand_x, min_part_ratio=args.min_part_ratio, special_spec=special_spec)
    print('ATLAS_OK id=' + args.id + ' size=1024x2048 bytes=' + str(Path(out_atlas).stat().st_size) + ' meta=' + meta['metaPath'])
    print('PREVIEW=' + meta['preview'])
    if meta['warnings']:
        print('WARNINGS (' + str(len(meta['warnings'])) + '):')
        for w in meta['warnings']:
            print('  - ' + w)


if __name__ == '__main__':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    main()
