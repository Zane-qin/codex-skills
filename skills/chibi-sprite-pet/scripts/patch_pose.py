#!/usr/bin/env python3
"""Surgically replace ONE pose in an existing sprite atlas without touching the other 31 poses.

Keeps the existing anchor (ox, oy) unchanged by default and matches the old pose's rendered height
so rerolled frames or single-pose replacements drop straight into the engine.
Also writes a build-meta JSON compatible with merge_pet_meta.mjs (existing anchors + merged special points).
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, Path(__file__).resolve().parent)
import pose_packs as pp  # noqa: E402
import build_atlas as ba  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

COLS, ROWS, CELL = pp.ATLAS_COLS, pp.ATLAS_ROWS, pp.CELL_PX


def load_pose_source(args):
    if args.single_image:
        with Image.open(args.single_image) as src:
            im = src.convert('RGBA')
        bg = args.bg
        if bg == 'auto':
            bg = 'transparent' if im.getchannel('A').getextrema()[0] < 200 else 'white'
        if bg == 'white':
            arr = np.array(im)
            bgm, _ = ba.flood_white(arr[:, :, :3].astype(int))
            arr[:, :, 3] = np.where(bgm, 0, 255).astype(np.uint8)
            im = Image.fromarray(arr)
        a = im.getchannel('A')
        bb = a.getbbox()
        if not bb:
            raise RuntimeError('Single image has no foreground pixels')
        content = im.crop(bb)
        return content, False
    if not args.from_sheet:
        raise ValueError('Provide --from-sheet + --cell-index or --single-image')
    with Image.open(args.from_sheet) as src:
        im = src.convert('RGBA')
    bg = args.bg
    if bg == 'auto':
        bg = 'transparent' if im.getchannel('A').getextrema()[0] < 200 else 'white'
    gx, gy = args.cell_index % 2, args.cell_index // 2
    content, touch = ba.extract_cell(im, gx, gy, bg_mode=bg)
    return content, touch


def patch_pose(atlas_path, out_atlas, pose_name, content, mode='auto', scale=None, target_h=pp.TARGET_STAND_H, wall_hand_x=None, out_meta=None, meta_js=None, char_id=None, special_update=None):
    if pose_name not in pp.ATLAS_POSES:
        raise ValueError('Unknown pose ' + pose_name)
    idx = pp.ATLAS_INDEX[pose_name] if hasattr(pp, 'ATLAS_INDEX') else pp.ATLAS_POSES.index(pose_name)

    existing_anchors = {}
    existing_special = {}
    if meta_js:
        import subprocess
        node_code = "import('" + Path(meta_js).resolve().as_uri() + "').then(m=>{console.log(JSON.stringify({a:m.POSE_ANCHORS['" + char_id + "']||{},s:m.SPECIAL_POINTS['" + char_id + "']||{}}))})"
        r = subprocess.run(['node', '--input-type=module', '-e', node_code], capture_output=True, text=True, check=True)
        data = json.loads(r.stdout)
        existing_anchors = data['a']
        existing_special = data['s']
    if pose_name not in existing_anchors:
        raise ValueError('Anchor for pose ' + pose_name + ' not found in meta (provide --meta-js and --id matching existing character, or pass anchors)')

    a0 = existing_anchors[pose_name]
    with Image.open(atlas_path) as src_atlas:
        atlas = src_atlas.convert('RGBA')
    if atlas.size != (COLS * CELL, ROWS * CELL):
        raise ValueError('Expected atlas size ' + str((COLS * CELL, ROWS * CELL)) + ', got ' + str(atlas.size))

    # Measure current pose content height in the existing atlas cell (in 320 logical units)
    col, row = idx % COLS, idx // COLS
    old_cell = atlas.crop((col * CELL, row * CELL, (col + 1) * CELL, (row + 1) * CELL))
    oa = np.asarray(old_cell.getchannel('A'))
    ys, xs = np.where(oa > 24)
    old_h_320 = (ys.max() + 1 - ys.min()) * (ba.CANVAS / CELL) if len(ys) else target_h
    old_w_320 = (xs.max() + 1 - xs.min()) * (ba.CANVAS / CELL) if len(xs) else target_h

    if scale is None:
        scale = min(old_h_320 / max(1, content.height), (old_w_320 * 1.6) / max(1, content.width)) if mode == 'keep' else (target_h / max(1, content.height))
    cr = ba.resize_cr(content, scale)
    c320 = Image.new('RGBA', (ba.CANVAS, ba.CANVAS), (0, 0, 0, 0))
    nw, nh = cr.size

    fam = mode if mode in ('ground', 'wall', 'ceiling', 'center') else ('wall' if pose_name.startswith('wall-') else ('ceiling' if pose_name.startswith('ceil-') else ('center' if pose_name in ('rider-kick', 'tumble', 'drag-held') else 'ground')))
    if fam == 'wall':
        # Place leftmost solid hand pixel at ox, bottom at oy
        tmp = Image.new('RGBA', (ba.CANVAS, ba.CANVAS), (0, 0, 0, 0))
        tmp.alpha_composite(cr, (int(round(160 - nw / 2)), int(round(ba.GROUND_Y - nh))))
        tarr = np.array(tmp)
        ys2, xs2 = np.where(tarr[:, :, 3] > 20)
        cc = tmp.crop((int(xs2.min()), int(ys2.min()), int(xs2.max()) + 1, int(ys2.max()) + 1))
        sxs = np.where((tarr[:, :, 3] > 110).any(axis=0))[0]
        hand_in = (int(sxs.min()) if len(sxs) else int(xs2.min())) - int(xs2.min())
        px = int(round(a0['ox'] - hand_in))
        py = int(round(a0['oy'] - cc.height))
        c320.alpha_composite(cc, (px, py))
    elif fam == 'ceiling':
        px = int(round(a0['ox'] - nw / 2))
        py = int(round(a0['oy']))
        c320.alpha_composite(cr, (px, py))
    elif fam == 'center':
        px = int(round(a0['ox'] - nw / 2))
        py = int(round(a0['oy'] - nh / 2))
        c320.alpha_composite(cr, (px, py))
    else:
        px = int(round(a0['ox'] - nw / 2))
        py = int(round(a0['oy'] - nh))
        c320.alpha_composite(cr, (px, py))

    c256 = c320.resize((CELL, CELL), Image.Resampling.LANCZOS)
    atlas.paste(c256, (col * CELL, row * CELL))
    Path(out_atlas).parent.mkdir(parents=True, exist_ok=True)
    atlas.save(out_atlas, format='WEBP', quality=92, method=6)

    # Compute optional updated special points on this new pose canvas (320 logical space)
    merged_special = dict(existing_special)
    for sname, spec in (special_update or {}).items():
        merged_special[sname] = ba.compute_special({pose_name: c320}, {sname: spec})[sname]

    # Full anchors dict: keep all existing, override just this pose with same anchor (or recomputed if px shift)
    full_anchors = dict(existing_anchors)
    full_anchors[pose_name] = dict(a0)
    build_json = {
        'id': char_id,
        'anchors': full_anchors,
        'special': merged_special,
        'poseOrder': list(pp.ATLAS_POSES),
        'patchedPose': pose_name,
        'atlas': str(Path(out_atlas).resolve()),
        'scaleUsed': round(scale, 5),
    }
    if out_meta:
        Path(out_meta).parent.mkdir(parents=True, exist_ok=True)
        Path(out_meta).write_text(json.dumps(build_json, ensure_ascii=False, indent=2), encoding='utf-8')
    return build_json


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--atlas', required=True, help='Existing atlas.webp to patch')
    ap.add_argument('--out', required=True, help='Output atlas.webp path (use --in-place to overwrite --atlas explicitly)')
    ap.add_argument('--in-place', action='store_true')
    ap.add_argument('--pose', required=True, help='Pose name to replace, e.g. sig-1 or ceil-climb-a')
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--single-image', help='Single full-body pose image (transparent or white bg)')
    src.add_argument('--from-sheet', help='2x2 sprite sheet PNG')
    ap.add_argument('--cell-index', type=int, default=0, help='Cell index 0..3 when using --from-sheet')
    ap.add_argument('--bg', choices=['auto', 'transparent', 'white'], default='auto')
    ap.add_argument('--mode', choices=['auto', 'keep', 'ground', 'wall', 'ceiling', 'center'], default='auto')
    ap.add_argument('--scale', type=float, help='Explicit scale override (input px -> 320 logical px)')
    ap.add_argument('--meta-js', help='Repo pet-atlas-meta.js path (needed to preserve existing anchors & specials)')
    ap.add_argument('--id', required=True, help='Character id key in POSE_ANCHORS / SPECIAL_POINTS')
    ap.add_argument('--special-json', help='JSON file of special points to (re)compute on patched pose: {name: {method:"right_hand"}} or {name:{"pose":...}}')
    ap.add_argument('--out-meta', help='Output build-meta JSON path for merge_pet_meta.mjs')
    args = ap.parse_args()

    out_atlas = args.atlas if args.in_place else args.out
    if not args.in_place and Path(out_atlas).resolve() == Path(args.atlas).resolve():
        ap.error('Output equals --atlas; pass --in-place explicitly to overwrite in place')
    special_update = json.loads(Path(args.special_json).read_text(encoding='utf-8')) if args.special_json else None
    # Allow {"beamHand": {"method": "right_hand"}} without pose field -> bind to patched pose
    if special_update:
        for k, v in list(special_update.items()):
            if isinstance(v, dict) and 'pose' not in v:
                v = dict(v, pose=args.pose)
                special_update[k] = v

    content, touch = load_pose_source(args)
    bj = patch_pose(args.atlas, out_atlas, args.pose, content, mode=args.mode, scale=args.scale, meta_js=args.meta_js, char_id=args.id, out_meta=args.out_meta, special_update=special_update)
    print('PATCH_POSE_OK id=' + args.id + ' pose=' + args.pose + ' atlas=' + str(Path(out_atlas).resolve()) + ' scale=' + str(bj['scaleUsed']))
    if touch:
        print('WARN source cell content touched inset border before placement')
    if args.out_meta and args.meta_js:
        ms = Path(__file__).resolve().parent / 'merge_pet_meta.mjs'
        import subprocess
        subprocess.run(['node', str(ms), '--meta', args.meta_js, '--add', args.out_meta], check=True)


if __name__ == '__main__':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    main()
