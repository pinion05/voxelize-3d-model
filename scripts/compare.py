#!/usr/bin/env python3
"""원본 모델 ↔ 복셀 비교 캡처 — three.js 로 같은 카메라·같은 조명·같은 재질 파라미터로 그린 뒤 헤드리스 크롬으로 찍는다.

    python3 compare.py --orig 모델.glb --voxel 모델_voxel.glb --out 캡처폴더              # 다각도 비교 3장 + 히어로 + 회전 GIF
    python3 compare.py --orig 모델.glb --voxel a24_voxel.glb,b32_voxel.glb,모델_voxel.glb --out 캡처폴더 --shots ladder
                                                                                   # 해상도 사다리 1장 (--voxel 2개 이상)

shot   : sheet   compare_front.png · compare_side.png · compare_rear.png  — 각 2각도 × (원본 / 복셀), 아래가 복셀
         pair    compare_hero.png   앞 3/4 한 쌍(크게)
         gif     compare_turntable.gif   원본 | 복셀 회전 (ffmpeg 필요)
         ladder resolutions.png     복셀 여러 개를 같은 카메라로
         viewer  viewer.png         three.js 뷰어(viewer.html) 스크린샷 (--viewer-html 로 파일 지정)
         mp4     compare_turntable.mp4  원본 | 복셀 회전 MP4 (1080p30, ffmpeg 필요)
--vertical  을 주면 숏폼·릴스용 9:16 세로 배치: 위 = 원본, 아래 = 복셀 (1080x1920). pair·sheet 는 세로 스틸(vertical_*.png),
            mp4 는 세로 턴테이블이 된다.
원본은 기본적으로 복셀과 같은 재질 파라미터(비금속·무광)로 그린다 — 색·법선·투명도는 원본 것. 차이는 형태와 색뿐이다.
원본에서 감춘 오브젝트는 복셀 아카이브(<name>_voxel.npz)의 removed_plate_objects 에서 읽는다 (--hide 로 덮어씀).

필요: playwright(python) + Chrome 또는 Chromium, GIF 에는 ffmpeg. 없는 출력은 건너뛰고 알린다.
종료 코드: 0 = 성공 · 1 = 오류
"""
import argparse, functools, http.server, json, os, shutil, struct, subprocess, tempfile, threading, time, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
TEXT = {
    'en': dict(orig='Original', vox='Voxel', angles=[('Front 3/4', 32, 12), ('Front', 0, 8), ('Side', 90, 4),
                                                      ('Rear 3/4', 148, 12), ('Rear', 180, 8), ('Top', 90, 84)],
               tris=['{:,} triangles'], tris1='{:,} triangles', cells=['{}×{}×{}', '{3:,} solid voxels'],
               cells1='{0}×{1}×{2} · {3:,} solid voxels', res='res {}'),
    'ko': dict(orig='원본', vox='복셀', angles=[('앞 3/4', 32, 12), ('정면', 0, 8), ('측면', 90, 4),
                                            ('뒤 3/4', 148, 12), ('뒷면', 180, 8), ('위에서', 90, 84)],
               tris=['삼각형 {:,}개'], tris1='삼각형 {:,}개', cells=['{}×{}×{}', '솔리드 복셀 {3:,}개'],
               cells1='{0}×{1}×{2} · 솔리드 복셀 {3:,}개', res='해상도 {}'),
}


def log(*a): print('[compare]', *a, flush=True)


def glb_info(path):
    """GLB 의 JSON 청크에서 삼각형 수를 읽는다."""
    with open(path, 'rb') as f:
        head = f.read(20)
        if head[:4] != b'glTF':
            raise ValueError(f'GLB 가 아닌 파일: {path}')
        n = struct.unpack('<I', head[12:16])[0]
        j = json.loads(f.read(n))
    acc = j.get('accessors', [])
    tris = 0
    for m in j.get('meshes', []):
        for p in m.get('primitives', []):
            tris += acc[p['indices']]['count'] // 3 if 'indices' in p else acc[p['attributes']['POSITION']]['count'] // 3
    return dict(tris=tris)


def archive_meta(glb):
    """<name>_voxel.glb 옆의 <name>_voxel.npz meta (없으면 None)."""
    npz = glb[:-4] + '.npz' if glb.lower().endswith('.glb') else None
    if not npz or not os.path.exists(npz):
        return None
    import numpy as np
    z = np.load(npz, allow_pickle=False)
    return json.loads(str(z['meta']))


def build_models(a, T):
    """MODELS 사전과 shot 목록. 키: orig · vox(첫 복셀) · res0..(사다리용, 같은 파일에 라벨만 다름)"""
    files = {'/m/orig.glb': a.orig}
    meta = archive_meta(a.voxel[0])
    hide = a.hide if a.hide is not None else (meta or {}).get('removed_plate_objects', [])
    models = {'orig': dict(url='/m/orig.glb', kind='orig', mat=a.mat, hide=hide,
                           label=T['orig'], sub=[x.format(glb_info(a.orig)['tris']) for x in T['tris']],
                           sub1=T['tris1'].format(glb_info(a.orig)['tris']))}
    ladder = []
    for i, v in enumerate(a.voxel):
        url = f'/m/vox{i}.glb'
        files[url] = v
        m = meta if i == 0 else archive_meta(v)
        if m and m.get('grid') and m.get('solid_voxels'):
            gx, gy, gz = m['grid']
            cells = [x.format(gx, gy, gz, int(m['solid_voxels'])) for x in T['cells']]
            cells1 = T['cells1'].format(gx, gy, gz, int(m['solid_voxels']))
            res = max(int(x) for x in m['grid'])
        else:
            cells, res = None, None
        spec = dict(url=url, kind='voxel')
        if i == 0:
            models['vox'] = dict(spec, label=T['vox'], sub=cells, sub1=cells1)
        if len(a.voxel) > 1:
            models[f'res{i}'] = dict(spec, label=T['res'].format(res if res else i + 1), sub=cells)
            ladder.append(f'res{i}')
    shots = [s.strip() for s in a.shots.split(',') if s.strip()]
    for bad in [x for x in shots if x not in ('sheet', 'pair', 'gif', 'ladder', 'viewer', 'mp4')]:
        raise SystemExit(f'[compare] 오류: 모르는 shot `{bad}` — sheet, pair, gif, ladder, viewer, mp4')
    if 'ladder' in shots and not ladder:
        log('ladder 건너뜀 — 복셀 GLB 가 1개뿐 (--voxel 에 쉼표로 여러 개)')
        shots.remove('ladder')
    if 'viewer' in shots and not (a.viewer_html and os.path.isfile(a.viewer_html)):
        raise ValueError('shot viewer 에는 --viewer-html <viewer.html> 이 필요하다')
    if not shots:
        raise ValueError('만들 shot 이 없음')
    return models, files, shots, ladder


def hdr(fs, sub=False):
    """머리글 높이 = 제목 + (부제 한 줄) + 여백. 라벨이 머리글보다 높으면 위로 넘쳐 숨겨진다(실측)."""
    return round(fs * 1.15 + (fs * 0.66 * 1.35 + 3 if sub else 0) + 16)


def vjob(angle, fs=30, header=60, cell=(1080, 930)):
    """숏폼용 세로(9:16) 한 장: 위 = 원본, 아래 = 복셀, 같은 카메라. 모델 이름은 칸 안 왼쪽 위, 각도 이름은 머리글."""
    label, az, el = angle
    return dict(cell=list(cell), header=header, fs=fs, cellLabels=True,
                cols=[dict(label=label, az=az, el=el)], rows=[dict(model='orig'), dict(model='vox')])


VNAME = ['front3q', 'front', 'side', 'rear3q', 'rear', 'top']


def build_jobs(models, T, shots, ladder, vertical=False):
    A = T['angles']
    if vertical:
        if 'sheet' in shots:                                                 # 세로: 각도마다 한 장 (앞 3/4 포함)
            return [(f'vertical_{name}.png', vjob(ang, fs=34)) for name, ang in zip(VNAME, A)]
        if 'pair' in shots: return [('vertical_front3q.png', vjob(A[0], fs=34))]
        return []
    rows = [dict(model='orig', label=models['orig']['label'], sub=models['orig']['sub']),
            dict(model='vox', label=models['vox']['label'], sub=models['vox']['sub'])]
    J = []
    if 'sheet' in shots:
        for name, pair in (('front', A[0:2]), ('side', A[2:4]), ('rear', A[4:6])):
            J.append((f'compare_{name}.png', dict(cell=[660, 470], gutter=214, header=58, rows=rows,
                                                  cols=[dict(label=l, az=x, el=y) for l, x, y in pair])))
    if 'pair' in shots:                                   # 가로 나열: Original | Voxel (열=모델, 행=각도)
        l, x, y = A[0]
        J.append(('compare_hero.png', dict(cell=[840, 600], header=hdr(30, True), fs=30, axis='cols',
                                           cols=[dict(model='orig'), dict(model='vox')], rows=[dict(az=x, el=y)])))
    if 'ladder' in shots:
        n, nc = len(ladder), (2 if len(ladder) >= 4 else len(ladder))     # 4개 이상이면 2열
        J.append(('resolutions.png', dict(cell=[760, 540], cols=[{} for _ in range(nc)],
                                          rows=[{} for _ in range(-(-n // nc))], view=dict(az=32, el=14), cellLabels=True,
                                          cells=[dict(c=i % nc, r=i // nc, model=k) for i, k in enumerate(ladder)])))
    return J


class Server:
    """로컬 http 서버: 모델 파일(/m/*.glb)과 템플릿에서 만든 비교 페이지를 건다. GLTFLoader 는 file:// 로 못 읽는다."""
    def __init__(self, files, root=HERE):
        self.files, self.pages, self.seq, self.root = files, {}, 0, root
        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(self._handler, directory=root))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{srv.server_address[1]}'

    def _handler(self, *wa, **kw):
        files, pages = self.files, self.pages
        class H(http.server.SimpleHTTPRequestHandler):
            def do_GET(self):
                p = urllib.parse.urlparse(self.path).path
                if p in pages:
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Content-Length', str(len(pages[p])))
                    self.send_header('Cache-Control', 'no-store')
                    self.end_headers()
                    self.wfile.write(pages[p])
                    return
                super().do_GET()

            def translate_path(self, path):
                p = urllib.parse.urlparse(path).path
                return files[p] if p in files else super().translate_path(path)

            def log_message(self, *args):
                pass
        return H(*wa, **kw)

    def page(self, models, job, dpr):
        """템플릿에 값을 넣어 새 페이지를 등록하고 URL 을 돌려준다 (매번 다른 경로 — 캐시 회피)."""
        with open(os.path.join(HERE, 'compare_template.html'), encoding='utf-8') as f:
            html = f.read()
        for key, val in (('__MODELS__', models), ('__JOB__', job), ('__DPR__', dpr)):
            html = html.replace(key, json.dumps(val))
        self.seq += 1
        self.pages[f'/compare_{self.seq}.html'] = html.encode('utf-8')
        return self.base + f'/compare_{self.seq}.html'


def launch(p):
    args = ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist']
    errs = []
    tries = [{'channel': 'chrome'}, {}, {'channel': 'chromium'}]
    for kw in tries:
        try:
            return p.chromium.launch(args=args, **kw), ('Chrome' if kw.get('channel') == 'chrome' else 'Chromium')
        except Exception as e:
            errs.append(f"{kw.get('channel') or '내장 chromium'}: {(str(e).strip().splitlines() or ['?'])[-1][:110]}")
    raise RuntimeError('브라우저를 못 띄움 — Chrome 설치 또는 `playwright install chromium`\n  ' + '\n  '.join(errs))


READY = "document.title === 'ready' || document.title.startsWith('error')"


def wait_ready(page, errors, budget_s=240):
    """페이지가 준비될 때까지 10초씩 나눠 기다린다. CDN 리소스 로드 실패(net::ERR_*)는 금방 콘솔에 뜨니 그 자리에서 바로 실패시킨다
       — 기다리기만 하면 240초를 통째로 날린다(실측: net::ERR_SOCKET_NOT_CONNECTED 3건)."""
    from playwright.sync_api import TimeoutError as PWTimeoutError
    waited = 0
    while True:
        try:
            page.wait_for_function(READY, timeout=10000)
            return
        except PWTimeoutError:
            waited += 10
            if any('net::ERR_' in e for e in errors) or waited >= budget_s:      # 파비콘 404 같은 건 무시 — 네트워크 실패만
                raise


def open_page(browser, server, models, job, dpr, attempts=3):
    ctx = browser.new_context(viewport={'width': 1200, 'height': 800}, device_scale_factor=dpr)
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append('pageerror: ' + str(e)[:200]))
    page.on('console', lambda m: errors.append('console: ' + m.text[:200]) if m.type == 'error' else None)
    url = server.page(models, job, dpr)
    for k in range(attempts):
        del errors[:]
        page.goto(url)
        try:
            wait_ready(page, errors)
            break
        except Exception:
            if k == attempts - 1:
                ctx.close()
                raise RuntimeError(f'비교 페이지가 준비되지 않음 ({attempts}회 재로드)\n  ' + '\n  '.join(errors[:6] or ['(콘솔 오류 없음)']))
            log(f'페이지 준비 실패({k + 1}/{attempts}) — 다시 로드: ' + (errors[0] if errors else '시간 초과'))
    if page.title() != 'ready':
        ctx.close()
        raise RuntimeError('비교 페이지 오류: ' + page.title()[7:] + ('\n  ' + '\n  '.join(errors[:6]) if errors else ''))
    return ctx, page


def shoot_viewer(browser, server, a, out):
    """three.js 뷰어 스크린샷. 뷰어 폴더를 서버로 띄우고(모듈·GLB 는 file:// 로 못 읽는다) 제목이 ready 가 되면 찍는다."""
    name = os.path.basename(a.viewer_html)
    ctx = browser.new_context(viewport={'width': 1600, 'height': 900}, device_scale_factor=min(a.dpr, 1.5))
    page = ctx.new_page()
    page.goto(server.base + '/' + name)
    page.wait_for_function("document.title === 'ready' || document.title.startsWith('error')", timeout=240000)
    if page.title() != 'ready':
        raise RuntimeError('뷰어 오류: ' + page.title())
    page.wait_for_timeout(1500)                                         # 첫 프레임이 안정된 뒤
    page.screenshot(path=out)
    ctx.close()
    return out


def shoot(page, job, path):
    info = page.evaluate('j => window.__setJob(j)', job)
    page.set_viewport_size({'width': info['W'], 'height': info['H']})
    page.screenshot(path=path)
    return info


def make_turntable(browser, server, models, a, out, mp4=False):
    """원본 | 복셀 회전 한 바퀴. mp4=False 면 GIF(가로 나열), mp4=True 면 H.264 MP4(세로 배치는 --vertical)."""
    if not shutil.which('ffmpeg'):
        log(('MP4' if mp4 else 'GIF') + ' 건너뜀 — ffmpeg 없음')
        return None
    n, el = a.gif_frames, 10                                                # 한 바퀴 n장 · 앙각
    if mp4 and a.vertical:
        fps = max(1, a.mp4_fps)
        job = vjob(('', 32, el), fs=30, header=0, cell=(1080, 960))         # 1080x1920 정확히
    else:
        fps = 10
        job = dict(cell=[540, 380], header=hdr(24, True), fs=24, axis='cols',
                   cols=[dict(model='orig'), dict(model='vox')], rows=[dict(az=32, el=el)])
    tmp = tempfile.mkdtemp(prefix='voxcompare-')
    try:
        ctx, page = open_page(browser, server, models, job, 1.0 if mp4 else a.gif_dpr)
        info = page.evaluate('j => window.__setJob(j)', job)
        page.set_viewport_size({'width': info['W'], 'height': info['H']})
        for i in range(n):                                   # 마지막+1 장이 첫 장과 겹치지 않게 0..n-1
            page.evaluate('v => window.__renderFrame(v[0], v[1])', [32 + i * 360.0 / n, el])
            page.screenshot(path=os.path.join(tmp, f'f_{i:03d}.png'))
        ctx.close()
        if mp4:
            cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-framerate', str(fps), '-i', os.path.join(tmp, 'f_%03d.png'),
                   '-c:v', 'libx264', '-preset', 'slow', '-crf', '15', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', out]
        else:
            vf = ('split[a][b];[a]palettegen=max_colors=200:stats_mode=diff[p];'
                  '[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle')
            cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-framerate', str(fps), '-i', os.path.join(tmp, 'f_%03d.png'),
                   '-vf', vf, '-loop', '0', out]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not os.path.isfile(out):
            raise RuntimeError('ffmpeg 실패: ' + ' '.join(r.stderr.strip().splitlines()[-2:])[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def main():
    ap = argparse.ArgumentParser(description='원본 ↔ 복셀 비교 캡처 (three.js + 헤드리스 크롬)')
    ap.add_argument('--orig', help='원본 모델 (GLB/GLTF — 브라우저가 읽을 수 있는 것). viewer shot 만 있으면 생략 가능')
    ap.add_argument('--voxel', help='<name>_voxel.glb (여러 개는 쉼표 — 첫 것이 비교 대상, 전체가 사다리). viewer shot 만 있으면 생략 가능')
    ap.add_argument('--out', required=True, help='캡처 폴더')
    ap.add_argument('--shots', default='sheet,pair,gif', help='sheet,pair,gif,ladder,viewer (쉼표)')
    ap.add_argument('--hide', help='원본에서 감출 오브젝트 이름 (쉼표). 기본: 아카이브의 removed_plate_objects')
    ap.add_argument('--mat', choices=['match', 'pbr'], default='match', help='원본 재질: match=복셀과 같은 파라미터 · pbr=원본 그대로')
    ap.add_argument('--lang', choices=['en', 'ko'], default='en', help='이미지 속 글자 언어')
    ap.add_argument('--viewer-html', help='viewer.html 경로 — shot viewer 에서 찍는다')
    ap.add_argument('--vertical', action='store_true', help='숏폼·릴스용 9:16 세로 배치 (위 = 원본, 아래 = 복셀)')
    ap.add_argument('--mp4-fps', type=int, default=30, help='shot mp4 의 프레임레이트 (기본 30) — --gif-frames 장이 한 바퀴')
    ap.add_argument('--dpr', type=float, default=2.0, help='PNG 배율 (기본 2)')
    ap.add_argument('--gif-frames', type=int, default=40, help='GIF 한 바퀴 프레임 수 (기본 40)')
    ap.add_argument('--gif-dpr', type=float, default=1.0, help='GIF 배율 (기본 1.0) — 크면 파일이 무거워진다 (포르쉐 40장: 1.0→2.8MB, 1.2→4.0MB, 1.5→5.5MB)')
    a = ap.parse_args()
    if not (a.orig and a.voxel) and any(x.strip() not in ('viewer', '') for x in a.shots.split(',')):
        ap.error('--orig 과 --voxel 이 필요하다 (viewer shot 만 있을 때는 생략 가능)')
    a.voxel = a.voxel or ''
    a.voxel = [v for v in (s.strip() for s in a.voxel.split(',')) if v]
    a.hide = [s.strip() for s in a.hide.split(',')] if a.hide is not None else None
    for p in ([a.orig] if a.orig else []) + a.voxel:
        if not os.path.isfile(p):
            raise SystemExit(f'[compare] 오류: 파일 없음 — {p}')
    T = TEXT[a.lang]
    os.makedirs(a.out, exist_ok=True)
    if not a.voxel:                                                   # viewer 만 찍는다 — 모델 불필요
        if not (a.viewer_html and os.path.isfile(a.viewer_html)):
            raise SystemExit('[compare] 오류: --orig/--voxel 없이는 shot viewer 만 가능하고 --viewer-html <viewer.html> 이 필요하다')
        models, files, shots, ladder, jobs = {}, {}, ['viewer'], [], []
    else:
        models, files, shots, ladder = build_models(a, T)
        jobs = build_jobs(models, T, shots, ladder, a.vertical)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit('[compare] 오류: playwright 없음 — `pip install playwright` 후 Chrome 또는 `playwright install chromium`')
    t = time.time()
    root = os.path.dirname(os.path.abspath(a.viewer_html)) if (a.viewer_html and 'viewer' in shots) else HERE
    server = Server(files, root)
    made = []
    with sync_playwright() as p:
        browser, which = launch(p)
        log(f'브라우저 {which}' + (f' · 모델 {len(files)}개' if files else ''))
        if jobs:
            dpr = min(a.dpr, 1.5) if a.vertical else a.dpr                       # 세로 스틸은 1.5배(1620x2880)로 충분히 크다
            ctx, page = open_page(browser, server, models, jobs[0][1], dpr)
            for name, job in jobs:
                path = os.path.join(a.out, name)
                info = shoot(page, job, path)
                made.append(path)
                log(f'{name}  {info["W"]}×{info["H"]}px ×{dpr:g}  {os.path.getsize(path) / 1024:.0f}KB')
            ctx.close()
        failed = None
        if 'viewer' in shots:
            path = os.path.join(a.out, 'viewer.png')
            shoot_viewer(browser, server, a, path)
            made.append(path)
            log(f'viewer.png  {os.path.getsize(path) / 1024:.0f}KB')
        if 'gif' in shots:
            try:
                path = make_turntable(browser, server, models, a, os.path.join(a.out, "compare_turntable.gif"))
            except RuntimeError as e:                      # GIF 만들기가 실패해도 PNG 는 살린다 — 종료 코드로 알린다
                path, failed = None, str(e)
            if path:
                made.append(path)
                log(f'compare_turntable.gif  {a.gif_frames}장 ×{a.gif_dpr:g}  {os.path.getsize(path) / 1024:.0f}KB')
            elif failed:
                log('GIF 실패:', failed)
        if 'mp4' in shots:
            try:
                path = make_turntable(browser, server, models, a, os.path.join(a.out, 'compare_turntable.mp4'), mp4=True)
            except RuntimeError as e:
                path, failed = None, str(e)
            if path:
                made.append(path)
                log(f"compare_turntable.mp4  {a.gif_frames}장 · {max(1, a.mp4_fps)}fps · 한 바퀴 {a.gif_frames / max(1, a.mp4_fps):.1f}초  {os.path.getsize(path) / 1024:.0f}KB")
            elif failed:
                log('MP4 실패:', failed)
        browser.close()
    log(f'완료 {len(made)}개, {time.time() - t:.1f}s → {os.path.abspath(a.out)}')
    if failed:
        raise SystemExit('[compare] 종료 코드 1 — 만들지 못한 출력 있음')
    return made


if __name__ == '__main__':
    main()
