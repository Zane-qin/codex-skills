#!/usr/bin/env python3
"""Generate base reference images and/or the 8 canonical 2x2 sprite sheets via Seedream on Ark.

Examples:
  # Generate a clean front-view base character image on transparent background
  python generate_sheets.py --make-base --char nova --ref photo.png --desc "Cute chibi ..." --bg transparent --out base/nova.png

  # Generate all 8 sheets from an approved base PNG (dry run first to inspect prompts!)
  python generate_sheets.py --char nova --ref base/nova.png --subject "the cute chibi ..." --out sheets/nova --dry-run
  python generate_sheets.py --char nova --ref base/nova.png --subject "the cute chibi ..." --out sheets/nova --bg transparent
"""
import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pose_packs as pp  # noqa: E402
import ark_client as ac  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402


def read_text_override(text_arg, file_arg):
    if text_arg:
        return text_arg
    if file_arg:
        p = Path(file_arg)
        raw = p.read_text(encoding='utf-8')
        if p.suffix.lower() == '.json':
            d = json.loads(raw)
            return d.get('text') or d.get('signature') or d.get('spec') or raw
        return raw
    return None


def inspect_sheet(path, bg):
    with Image.open(path) as im:
        rgba = im.convert('RGBA')
    W, H = rgba.size
    cw, ch = W // 2, H // 2
    arr = np.asarray(rgba)
    if bg == 'transparent':
        fg = arr[:, :, 3] > 24
    else:
        rgb = arr[:, :, :3].astype(int)
        cand = (rgb.min(axis=2) > 226) & ((rgb.max(axis=2) - rgb.min(axis=2)) < 26)
        fg = ~cand
    warnings = []
    cells = []
    for idx in range(4):
        gx, gy = idx % 2, idx // 2
        sub = fg[gy * ch:(gy + 1) * ch, gx * cw:(gx + 1) * cw]
        ys, xs = np.where(sub)
        if len(xs) < 200:
            warnings.append('cell_' + str(idx) + '_empty_or_tiny')
            cells.append({'index': idx, 'bbox': None, 'touchesEdge': True})
            continue
        x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
        touches = x0 <= 3 or y0 <= 3 or x1 >= cw - 3 or y1 >= ch - 3
        if touches:
            warnings.append('cell_' + str(idx) + '_touches_cell_edge')
        cells.append({'index': idx, 'bbox': [x0, y0, x1, y1], 'w': x1 - x0, 'h': y1 - y0, 'touchesEdge': touches})
    if bg == 'white':
        strip_v = fg[:, W // 2 - 4:W // 2 + 4].mean()
        strip_h = fg[H // 2 - 4:H // 2 + 4, :].mean()
        if strip_v > 0.12 or strip_h > 0.12:
            warnings.append('midline_not_clean_fg=' + str(round(max(strip_v, strip_h), 3)))
    return {'size': [W, H], 'cells': cells, 'warnings': warnings}


def parse_packs(arg):
    if not arg or arg == 'all':
        return list(pp.PACK_ORDER)
    if arg == 'base':
        return ['walk', 'emotes', 'actions']
    packs = [s.strip() for s in arg.split(',') if s.strip()]
    for p in packs:
        if p not in pp.PACK_ORDER:
            raise SystemExit('Unknown pack ' + p + '. Choose from ' + ', '.join(pp.PACK_ORDER) + ' (or all/base).')
    return packs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--char', required=True, help='Character id (lowercase slug), e.g. nova')
    ap.add_argument('--make-base', action='store_true', help='Generate a clean front-view base reference PNG and exit')
    ap.add_argument('--desc', help='Visual character description (required for --make-base; fallback subject for sheets)')
    ap.add_argument('--subject', help='Subject description for sheets (use visual-only traits; defaults to CHAR_EXAMPLES or --desc)')
    ap.add_argument('--ref', help='Reference image path (photo for --make-base; approved base PNG for sheets)')
    ap.add_argument('--out', help='Output PNG path (for --make-base) or output directory (for sheets)')
    ap.add_argument('--bg', choices=['transparent', 'white'], default='transparent')
    ap.add_argument('--model', help='Override Ark model id (defaults: transparent->5-0-flash sheets / 5-5 base, white->4-0)')
    ap.add_argument('--size', default=None, help='Primary size (default 1536x1536 for sheets, 1024x1024 for base)')
    ap.add_argument('--sizes', help='Comma-separated size fallbacks for HTTP 400 size errors')
    ap.add_argument('--packs', default='all', help='all | base | comma list of walk,emotes,actions,wall,ceiling,action-a,action-b,signature')
    ap.add_argument('--signature-text', help='Custom 4-cell spec text for signature pack')
    ap.add_argument('--signature-file', help='Path to .txt or .json containing custom signature pack spec')
    ap.add_argument('--action-a-text', help='Custom action-a pack spec override')
    ap.add_argument('--wall-text', help='Custom wall pack spec override')
    ap.add_argument('--workers', type=int, default=3)
    ap.add_argument('--force', action='store_true', help='Regenerate sheets even if output PNG already exists')
    ap.add_argument('--env-file', help='Path to .env file containing ARK_API_KEY=...')
    ap.add_argument('--dry-run', action='store_true', help='Write prompts JSON and exit without calling the API')
    args = ap.parse_args()

    if args.make_base:
        if not args.desc:
            ap.error('--make-base requires --desc')
        out = args.out or (args.char + '_base.png')
        model = args.model or ('doubao-seedream-5-5-261028' if args.bg == 'transparent' else 'doubao-seedream-4-0-20260415')
        size = args.size or '1024x1024'
        prompt = pp.base_prompt(args.desc, bg=args.bg)
        if args.dry_run:
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out + '.prompt.json').write_text(json.dumps({'prompt': prompt, 'model': model, 'size': size, 'bg': args.bg}, ensure_ascii=False, indent=2), encoding='utf-8')
            print('DRY RUN base prompt written next to ' + out)
            return
        if not args.ref:
            ap.error('--make-base requires --ref (user reference image)')
        st = ac.generate_image(prompt, out, ref_path=args.ref, model=model, size=size, bg=args.bg, sizes=args.sizes.split(',') if args.sizes else None, env_file=args.env_file)
        print('BASE_OK ' + json.dumps(st, ensure_ascii=False))
        return

    if not args.ref:
        ap.error('Sheets mode requires --ref pointing to the approved base character PNG')
    subject = args.subject or pp.CHAR_EXAMPLES.get(args.char) or args.desc
    if not subject:
        ap.error('Provide --subject (visual-only character description) or --desc')
    bg = args.bg
    model = args.model or ('doubao-seedream-5-0-flash-260915' if bg == 'transparent' else 'doubao-seedream-4-0-20260415')
    size = args.size or '1536x1536'
    sizes = args.sizes.split(',') if args.sizes else ['1536x1536', '2048x2048', '1024x1024']
    out_dir = Path(args.out or (args.char + '_sheets'))
    out_dir.mkdir(parents=True, exist_ok=True)
    overrides = {
        'signature': read_text_override(args.signature_text, args.signature_file),
        'action-a': args.action_a_text,
        'wall': args.wall_text,
    }
    packs = parse_packs(args.packs)
    prompts = {k: pp.pack_prompt(k, subject, bg=bg, char_id=args.char, signature_text=overrides['signature'] if k == 'signature' else None, action_a_text=overrides['action-a'] if k == 'action-a' else None, wall_text=overrides['wall'] if k == 'wall' else None) for k in packs}
    (out_dir / (args.char + '_prompts.json')).write_text(json.dumps(prompts, ensure_ascii=False, indent=2), encoding='utf-8')
    if args.dry_run:
        print('DRY RUN wrote ' + str(out_dir / (args.char + '_prompts.json')) + ' (' + str(len(prompts)) + ' pack prompts)')
        return

    def job(kind):
        out_path = str(out_dir / (args.char + '_' + kind + '.png'))
        if os.path.isfile(out_path) and os.path.getsize(out_path) > 50000 and not args.force:
            qa = inspect_sheet(out_path, bg)
            return {'pack': kind, 'skipped': True, 'path': out_path, 'qa': qa}
        st = ac.generate_image(prompts[kind], out_path, ref_path=args.ref, model=model, size=size, bg=bg, sizes=sizes, env_file=args.env_file)
        qa = inspect_sheet(out_path, bg)
        st.update(qa)
        st['warnings'] = qa['warnings']
        return {'pack': kind, 'skipped': False, 'path': out_path, 'qa': st}

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        results = list(ex.map(job, packs))
    for r in results:
        qa = r['qa']
        warn = (' WARN=' + ','.join(qa['warnings'])) if qa.get('warnings') else ''
        print(('SKIP ' if r['skipped'] else 'OK   ') + args.char + '_' + r['pack'] + ' size=' + str(qa['size']) + warn, flush=True)
    manifest = {'id': args.char, 'bg': bg, 'model': model, 'sheetsDir': str(out_dir.resolve()), 'results': results}
    (out_dir / (args.char + '_manifest.json')).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    bad = sum(1 for r in results if r['qa'].get('warnings'))
    print('SHEETS_DONE ok=' + str(len(results) - bad) + '/' + str(len(results)) + ' clean packs; rerun bad packs individually with --packs <kind> --force')


if __name__ == '__main__':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    main()
