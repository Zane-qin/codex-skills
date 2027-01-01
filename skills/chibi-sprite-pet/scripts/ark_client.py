"""Volcengine Ark images API client (stdlib urllib + Pillow). Never prints API keys."""
import base64
import io
import json
import os
import time
import urllib.error
import urllib.request
from PIL import Image

DEFAULT_ENDPOINT = 'https://ark.cn-beijing.volces.com/api/v3/images/generations'
DEFAULT_ENV_FILE = os.environ.get('ARK_ENV_FILE', '')


def load_api_key(env_var='ARK_API_KEY', env_file=None):
    k = (os.environ.get(env_var) or '').strip()
    if k:
        return k
    candidates = [p for p in (env_file, os.environ.get('ARK_ENV_FILE'), DEFAULT_ENV_FILE) if p]
    for p in candidates:
        if os.path.isfile(p):
            with open(p, encoding='utf-8') as f:
                for line in f:
                    s = line.strip()
                    if s.startswith(env_var + '='):
                        return s.split('=', 1)[1].strip().strip('"').strip("'")
    raise RuntimeError('Missing ' + env_var + '. Set environment variable or pass --env-file / ARK_ENV_FILE.')


def to_data_uri(path):
    with open(path, 'rb') as f:
        return 'data:image/png;base64,' + base64.b64encode(f.read()).decode('ascii')


def image_stats(raw_bytes):
    im = Image.open(io.BytesIO(raw_bytes))
    mode = im.mode
    rgba = im.convert('RGBA')
    a = rgba.getchannel('A')
    ex = a.getextrema()
    bb = a.getbbox()
    return {'size': list(im.size), 'mode': mode, 'alphaExtrema': list(ex), 'alphaBbox': list(bb) if bb else None}


def generate_image(prompt, out_path, ref_path=None, model='doubao-seedream-5-0-flash-260915', size='1536x1536', bg='transparent', sizes=None, timeout=300, max_attempts=5, env_file=None, endpoint=DEFAULT_ENDPOINT, no_proxy=True):
    """Generate one image via Ark and save to out_path. Returns image_stats dict.

    Retries on transient errors; steps through sizes on HTTP 400 size errors.
    For bg='white', omits background/output_format (model renders pure white background).
    """
    key = load_api_key(env_file=env_file)
    size_list = list(sizes) if sizes else [size, '2048x2048', '1024x1024']
    size_idx = 0
    payload_base = {
        'model': model,
        'prompt': prompt,
        'response_format': 'b64_json',
        'watermark': False,
    }
    if ref_path:
        payload_base['image'] = to_data_uri(ref_path)
    if bg == 'transparent':
        payload_base['background'] = 'transparent'
        payload_base['output_format'] = 'png'
    handlers = [urllib.request.ProxyHandler({})] if no_proxy else []
    opener = urllib.request.build_opener(*handlers)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    last_err = None
    for attempt in range(1, max_attempts + 1):
        payload = dict(payload_base)
        payload['size'] = size_list[min(size_idx, len(size_list) - 1)]
        body = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(endpoint, data=body, headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
        try:
            with opener.open(req, timeout=timeout) as r:
                data = json.loads(r.read().decode('utf-8'))
            raw = base64.b64decode(data['data'][0]['b64_json'])
            with open(out_path, 'wb') as f:
                f.write(raw)
            st = image_stats(raw)
            st.update({'attempts': attempt, 'model': model, 'requestedSize': payload['size'], 'outPath': out_path})
            return st
        except urllib.error.HTTPError as e:
            err_txt = e.read().decode('utf-8', errors='replace')[:500]
            last_err = RuntimeError('HTTP ' + str(e.code) + ': ' + err_txt)
            if e.code == 400 and 'size' in err_txt.lower() and size_idx < len(size_list) - 1:
                size_idx += 1
                continue
            time.sleep(min(4 * attempt, 15))
        except Exception as ex:
            last_err = ex
            time.sleep(min(4 * attempt, 15))
    raise RuntimeError('Image generation failed after ' + str(max_attempts) + ' attempts for ' + out_path + ': ' + str(last_err))
