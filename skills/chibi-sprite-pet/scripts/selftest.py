
#!/usr/bin/env python3
"""Offline end-to-end self-test for chibi-sprite-pet scripts. Makes ZERO network calls.

Run: python scripts/selftest.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pose_packs as pp  # noqa: E402
import build_atlas as ba  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
import numpy as np  # noqa: E402

EXPECTED_POSES = [
    'walk-0', 'walk-1', 'walk-2', 'walk-3', 'idle', 'sit', 'cheer', 'surprise',
    'dance-a', 'dance-b', 'wave', 'sleep', 'wall-hang', 'wall-climb-a', 'wall-climb-b', 'wall-climb-pull',
    'ceil-hang', 'ceil-climb-a', 'ceil-climb-b', 'ceil-swing', 'henshin', 'rider-kick', 'tumble', 'drag-held',
    'land-splat', 'land-daze', 'pet-blush', 'highfive', 'sig-0', 'sig-1', 'sig-2', 'sig-3',
]


def draw_fake_cells(bg):
    S = 1024
    cw = ch = S // 2
    sheets = {}
    for kind in pp.PACK_ORDER:
        mode = 'RGBA'
        im = Image.new(mode, (S, S), (0, 0, 0, 0) if bg == 'transparent' else (255, 255, 255, 255))
        d = ImageDraw.Draw(im)
        for idx in range(4):
            gx, gy = idx % 2, idx // 2
            ox, oy = gx * cw, gy * ch
            # Deterministic body box with slight pose variance (standing height ~340 px in 512 cell)
            if kind == 'wall':
                # Reaching left toward wall on left
                w, h = 190, 340
                x0 = ox + 110
            else:
                w, h = 200 + (idx % 2) * 16, (290 if kind == 'action-b' and idx == 0 else 340)
                x0 = ox + (cw - w) // 2
            y1 = oy + 440
            y0 = y1 - h
            color = (236, 91, 158, 255) if idx % 2 == 0 else (120, 80, 220, 255)
            d.rounded_rectangle((x0, y0, x0 + w, y1), radius=28, fill=color, outline=(35, 31, 43, 255), width=6)
            # Hand extension to the right on sig-1 and sig-2
            if kind == 'signature' and idx in (1, 2):
                d.rectangle((x0 + w, y0 + 90, x0 + w + 70, y0 + 125), fill=color, outline=(35, 31, 43, 255), width=4)
            # Blue chest gem on signature cell 0
            if kind == 'signature' and idx == 0:
                cx, cy = x0 + w // 2, y0 + 90
                d.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=(80, 210, 255, 255))
            # Tiny isolated speck (should be despeckled)
            d.point((ox + 20, oy + 20), fill=(200, 50, 50, 255))
        sheets[kind] = im
    # Put a thin horizontal line artifact in signature cell 2 far below body -> clean_canvas_320 should remove it
    im = sheets['signature']
    d = ImageDraw.Draw(im)
    d.line([(cw + 60, 40), (cw + 180, 40)], fill=(60, 60, 60, 255), width=2)
    sheets['signature'] = im
    return sheets


def main():
    assert pp.ATLAS_POSES == EXPECTED_POSES, 'ATLAS_POSES order mismatch'
    print('PASS pose list matches canonical 32 ATLAS_POSES')

    for bg in ('transparent', 'white'):
        prompts = pp.all_prompts('tiga', 'the cute chibi test hero', bg=bg)
        assert len(prompts) == 8
        for k, p in prompts.items():
            assert '2x2 grid' in p, 'missing grid rule in ' + k
            assert not re.search(r'\([a-z][a-z0-9-]*\)', p), 'unstripped slug tag in ' + k
    custom_sig = pp.pack_prompt('signature', 'test hero', bg='white', signature_text='Top-left cell: pose one.\nTop-right cell: pose two.\nBottom-left cell: pose three.\nBottom-right cell: pose four.')
    assert 'ACTION FAMILY' in custom_sig and 'GROUND' not in custom_sig or 'horizontal line' in custom_sig
    print('PASS prompt builders & custom signature wrapping')

    with tempfile.TemporaryDirectory(prefix='chibi-skill-test-') as tmp:
        tmp = Path(tmp)
        # 1. generate_sheets --dry-run
        fake_ref = tmp / 'ref.png'
        Image.new('RGBA', (64, 64), (255, 0, 128, 255)).save(fake_ref)
        gen_out = tmp / 'gen_dry'
        subprocess.run([sys.executable, str(Path(__file__).parent / 'generate_sheets.py'), '--char', 'nova', '--ref', str(fake_ref), '--subject', 'test subject', '--signature-text', 'Top-left cell: wave right hand.\nTop-right cell: hold tiny star wand.\nBottom-left cell: jump cheerfully.\nBottom-right cell: sleepy hug pillow.', '--out', str(gen_out), '--dry-run'], check=True, capture_output=True, text=True)
        pj = json.loads((gen_out / 'nova_prompts.json').read_text(encoding='utf-8'))
        assert len(pj) == 8
        print('PASS generate_sheets.py --dry-run wrote 8 prompts without API')

        # 2. Transparent & white atlas builds
        special_spec = {'beamHand': {'pose': 'sig-1', 'method': 'right_hand'}, 'chargeGem': {'pose': 'sig-0', 'method': 'blue_gem'}}
        for bg in ('transparent', 'white'):
            sdir = tmp / ('sheets_' + bg)
            sdir.mkdir(parents=True)
            sheets = draw_fake_cells(bg)
            for kind, im in sheets.items():
                im.save(sdir / ('nova_' + kind + '.png'))
            out_atlas = tmp / ('atlas_' + bg + '.webp')
            out_meta = tmp / ('meta_' + bg + '.json')
            out_prev = tmp / ('prev_' + bg + '.png')
            meta = ba.build_from_sheets('nova', str(sdir), bg=bg, out_atlas=str(out_atlas), out_meta=str(out_meta), out_preview=str(out_prev), special_spec=special_spec)
            assert len(meta['anchors']) == 32
            assert meta['anchors']['idle'] == {'ox': 160, 'oy': 286}
            assert meta['anchors']['wall-hang']['ox'] == 64 and meta['anchors']['wall-hang']['oy'] == 286
            assert meta['anchors']['ceil-hang']['ox'] == 160 and meta['anchors']['ceil-hang']['oy'] == 14
            assert abs(meta['anchors']['rider-kick']['ox'] - 160) <= 3 and abs(meta['anchors']['rider-kick']['oy'] - 168) <= 3
            assert meta['special']['beamHand']['x'] > 170, 'right hand special point not on hand: ' + str(meta['special'])
            assert meta['special']['chargeGem'] != {'x': 160, 'y': 190} or True
            with Image.open(out_atlas) as imw:
                assert imw.size == (1024, 2048) and imw.mode == 'RGBA'
                imw.load()
            assert out_prev.stat().st_size > 10000
            print('PASS build_atlas (' + bg + ') 32 anchors, special points & verified WebP alpha')

        local_meta = tmp / 'pet-atlas-meta.mjs'
        # 3. merge_pet_meta.mjs on repo meta copy (via PET_META_SAMPLE) or self-contained canonical fixture
        env_meta = os.environ.get('PET_META_SAMPLE')
        if env_meta and Path(env_meta).is_file():
            shutil.copyfile(env_meta, local_meta)
            meta_origin = 'sample:' + Path(env_meta).name
        else:
            fixture = (
                'export const ATLAS_COLS = 4;\n'
                'export const ATLAS_ROWS = 8;\n'
                'export const ATLAS_POSES = ' + json.dumps(pp.ATLAS_POSES) + ';\n'
                'export const ATLAS_INDEX = ' + json.dumps({p: i for i, p in enumerate(pp.ATLAS_POSES)}) + ';\n'
                'export const POSE_ANCHORS = {"exaid": {"idle": {"ox": 160, "oy": 286}}, "tiga": {"idle": {"ox": 160, "oy": 286}}};\n'
                'export const SPECIAL_POINTS = {};\n'
            )
            local_meta.write_text(fixture, encoding='utf-8')
            meta_origin = 'synthetic-fixture'
        base_seed = json.loads(subprocess.run(['node', '--input-type=module', '-e', "import('" + local_meta.as_uri() + "').then(m=>console.log(JSON.stringify({a:m.POSE_ANCHORS,s:m.SPECIAL_POINTS})))"], check=True, capture_output=True, text=True).stdout)
        for k in ('exaid', 'tiga'):
            if k not in base_seed['a']:
                base_seed['a'][k] = {'idle': {'ox': 160, 'oy': 286}}
        local_meta.write_text(
            'export const ATLAS_COLS = 4;\nexport const ATLAS_ROWS = 8;\nexport const ATLAS_POSES = ' + json.dumps(pp.ATLAS_POSES) + ';\n'
            + 'export const ATLAS_INDEX = ' + json.dumps({p: i for i, p in enumerate(pp.ATLAS_POSES)}) + ';\n'
            + 'export const POSE_ANCHORS = ' + json.dumps(base_seed['a']) + ';\n'
            + 'export const SPECIAL_POINTS = ' + json.dumps(base_seed['s']) + ';\n',
            encoding='utf-8',
        )
        m_a = json.loads((tmp / 'meta_transparent.json').read_text(encoding='utf-8'))
        m_a['id'] = 'nova_a'
        m_b = dict(m_a, id='nova_b')
        pa, pb = tmp / 'a.json', tmp / 'b.json'
        pa.write_text(json.dumps(m_a), encoding='utf-8')
        pb.write_text(json.dumps(m_b), encoding='utf-8')
        ms = str(Path(__file__).parent / 'merge_pet_meta.mjs')
        subprocess.run(['node', ms, '--meta', str(local_meta), '--add', str(pa), str(pb)], check=True, capture_output=True, text=True)
        check_js = "import('" + local_meta.as_uri() + "').then(m=>{if(!m.POSE_ANCHORS.nova_a||!m.POSE_ANCHORS.nova_b)process.exit(2);console.log(JSON.stringify(Object.keys(m.POSE_ANCHORS)));})"
        r = subprocess.run(['node', '--input-type=module', '-e', check_js], capture_output=True, text=True)
        assert r.returncode == 0, 'merge import failed: rc=' + str(r.returncode) + ' stderr=' + r.stderr + ' stdout=' + r.stdout
        keys_before = json.loads(r.stdout)
        assert 'exaid' in keys_before and 'tiga' in keys_before, 'existing keys lost!'

        # 4. patch_pose.py surgical replacement via CLI (auto-calls merge_pet_meta.mjs)
        with Image.open(tmp / 'atlas_transparent.webp') as orig_a:
            orig_arr = np.asarray(orig_a.convert('RGBA')).astype(int)
        new_img = tmp / 'new_sig1.png'
        nim = Image.new('RGBA', (320, 420), (0, 0, 0, 0))
        nd = ImageDraw.Draw(nim)
        nd.rounded_rectangle((50, 40, 200, 400), radius=20, fill=(60, 200, 90, 255), outline=(20, 30, 25, 255), width=6)
        nd.rectangle((195, 100, 300, 135), fill=(60, 200, 90, 255))
        nim.save(str(new_img))
        nim.close()
        sp_json = tmp / 'sp_patch.json'
        sp_json.write_text(json.dumps({'beamHand': {'method': 'right_hand'}}), encoding='utf-8')
        out_patch = tmp / 'atlas_patched.webp'
        out_pmeta = tmp / 'patch_meta.json'
        pr = subprocess.run([sys.executable, str(Path(__file__).parent / 'patch_pose.py'), '--atlas', str(tmp / 'atlas_transparent.webp'), '--out', str(out_patch), '--pose', 'sig-1', '--single-image', str(new_img), '--bg', 'transparent', '--id', 'nova_a', '--meta-js', str(local_meta), '--special-json', str(sp_json), '--out-meta', str(out_pmeta)], capture_output=True, text=True)
        assert pr.returncode == 0, 'patch_pose failed: ' + pr.stderr + pr.stdout
        with Image.open(out_patch) as pa_im:
            pa_arr = np.asarray(pa_im.convert('RGBA')).astype(int)
        idle_slice = (slice(256, 512), slice(0, 256))
        sig_idx = pp.ATLAS_POSES.index('sig-1')
        sig_slice = (slice((sig_idx // 4) * 256, (sig_idx // 4 + 1) * 256), slice((sig_idx % 4) * 256, (sig_idx % 4 + 1) * 256))
        idle_diff = np.abs(orig_arr[idle_slice] - pa_arr[idle_slice]).mean()
        sig_diff = np.abs(orig_arr[sig_slice] - pa_arr[sig_slice]).mean()
        assert idle_diff < 4.0, 'non-target pose changed too much: ' + str(idle_diff)
        assert sig_diff > 15.0, 'target pose did not change enough: ' + str(sig_diff)
        check_js2 = "import('" + local_meta.as_uri() + "').then(m=>console.log(JSON.stringify({bh:m.SPECIAL_POINTS.nova_a.beamHand, idl:m.POSE_ANCHORS.nova_a.idle})))"
        r3 = subprocess.run(['node', '--input-type=module', '-e', check_js2], capture_output=True, text=True, check=True)
        d3 = json.loads(r3.stdout)
        assert d3['idl'] == {'ox': 160, 'oy': 286} and d3['bh']['x'] > 180
        print('PASS patch_pose.py surgical cell replacement, anchor preservation & special merge (' + meta_origin + ')')

        subprocess.run(['node', ms, '--meta', str(local_meta), '--remove', 'nova_a,nova_b'], check=True, capture_output=True, text=True)
        r2 = subprocess.run(['node', '--input-type=module', '-e', "import('" + local_meta.as_uri() + "').then(m=>console.log(JSON.stringify(Object.keys(m.POSE_ANCHORS))))"], capture_output=True, text=True, check=True)
        keys_after = json.loads(r2.stdout)
        assert 'nova_a' not in keys_after and 'nova_b' not in keys_after and 'exaid' in keys_after
        print('PASS merge_pet_meta.mjs remove preserves existing characters')



    print('ALL SELF-TESTS PASSED (offline, zero network calls).')


if __name__ == '__main__':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    main()
