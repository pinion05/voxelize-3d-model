#!/usr/bin/env python3
"""derive.py — 좌표맵 아카이브 → 모든 출력. numpy 만 필요(Blender 불필요), 결정론적.

좌표맵이 실체다.
  1단계 복셀화 (voxelize.py, Blender): 모델 → 좌표맵 아카이브 <name>_voxel.npz. 무겁고 재현 조건(모델 파일·Blender 버전)이 까다롭다.
  2단계 생성   (이 파일):            좌표맵 아카이브 → GLB · VOX · VOXTXT(텍스트) · three.js 뷰어. 1초 이내.
아카이브만 있으면 원본 모델·Blender 없이 어떤 출력이든 다시 만들 수 있다. 내보내기 규칙을 고쳤으면 1단계를 다시 돌리지 말고
여기만 다시 돌린다 (실측 교훈: 내보내기 버그를 고칠 때마다 Blender 복셀화을 처음부터 다시 돌았다).

  python3 derive.py <name>_voxel.npz                     # GLB·VOX·뷰어를 아카이브 옆에 다시 쓰고 셀프체크
  python3 derive.py <name>_voxel.npz --text 9            # + 텍스트 복셀(VOXTXT), 팔레트 상한 9
  python3 derive.py <name>_voxel.npz --vox-shell --no-viewer --out 다른폴더

아카이브 형식 (voxel-map 1): occ bool (W,L,H) 점유 · rgb uint8 (W,L,H,3) sRGB 색 · meta JSON(격자·복셀 크기·출처).
GLB 색도 아카이브의 8비트에서 만들므로, 모든 출력의 색 정밀도는 아카이브와 같다.
"""
import sys, os, json, struct, time, argparse
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import voxtxt

# ───────────────────────── 격자 테이블 (voxelize.py·selfcheck.py 와 같아야 한다 — 로드 때 서로 대조) ─────────────────────────
DIRS = [(-1,0,0), (1,0,0), (0,-1,0), (0,1,0), (0,0,-1), (0,0,1)]
# 면 코너(격자점 0/1 오프셋). 바깥에서 봤을 때 CCW → 법선이 방향과 일치.
FACE_CORNERS = {
    (-1,0,0): [(0,0,0), (0,0,1), (0,1,1), (0,1,0)],
    ( 1,0,0): [(1,0,0), (1,1,0), (1,1,1), (1,0,1)],
    (0,-1,0): [(0,0,0), (1,0,0), (1,0,1), (0,0,1)],
    (0, 1,0): [(0,1,0), (0,1,1), (1,1,1), (1,1,0)],
    (0,0,-1): [(0,0,0), (0,1,0), (1,1,0), (1,0,0)],
    (0,0, 1): [(0,0,1), (1,0,1), (1,1,1), (0,1,1)],
}
for _d, _cs in FACE_CORNERS.items():
    _a, _b, _c = (np.array(x, float) for x in _cs[:3])
    assert np.allclose(np.cross(_b - _a, _c - _a), np.array(_d, float)), f"면 코너 테이블 오류 {_d}"


def nb(a, d, fill=0):
    """a의 각 셀을 방향 d의 이웃 값으로 시프트. 경계 밖은 fill. a: (Nx,Ny,Nz[,C])"""
    pad = [(1,1)]*3 + [(0,0)]*(a.ndim-3)
    p = np.pad(a, pad, mode='constant', constant_values=fill)
    sl = tuple(slice(1 + d[i], 1 + d[i] + a.shape[i]) for i in range(3))
    return p[sl]


def srgb2lin(c): return np.where(c <= 0.04045, c/12.92, ((c+0.055)/1.055)**2.4)


def load(path):
    """아카이브 → (occ bool, rgb uint8, meta dict). 형식이 다르면 ValueError."""
    d = np.load(path, allow_pickle=False)
    occ = d['occ'].astype(bool); rgb = d['rgb']
    if occ.ndim != 3 or rgb.shape != occ.shape + (3,) or rgb.dtype != np.uint8:
        raise ValueError(f"좌표맵 형식 이상: occ {occ.shape} {occ.dtype}, rgb {rgb.shape} {rgb.dtype} (voxel-map 1: occ (W,L,H), rgb uint8 (W,L,H,3))")
    meta = json.loads(str(d['meta'])) if 'meta' in d else {}
    return occ, rgb, meta


def shell(occ):
    """겉면 복셀 = 6방향 중 하나라도 비어 있는 복셀. occ 만에서 계산하므로 아카이브에 따로 저장할 필요 없다."""
    return occ & ~np.logical_and.reduce([nb(occ, d, False) for d in DIRS])


# ───────────────────────── GLB ─────────────────────────
def face_arrays(occ, rgb8, vox_m):
    """렌더 서피스 면: 방향 d 의 이웃이 비어 있는 복셀만(접촉 계산). 방향 순서 = DIRS.
       반환 P (면×4, 3) 위치[Z-up, 격자 중심 원점, 복셀 단위 × vox_m] · N 법선 · C 선형색 float32(아카이브 8비트에서)."""
    origin = np.array(occ.shape, float) / 2
    lin = srgb2lin(rgb8.astype(np.float64) / 255)
    P = []; N = []; C = []
    for d in DIRS:
        idx = np.argwhere(occ & ~nb(occ, d, False))
        if len(idx) == 0: continue
        n = len(idx)
        corners = idx[:, None, :] + np.array(FACE_CORNERS[d], np.int64)[None, :, :]
        P.append(((corners - origin) * vox_m).reshape(-1, 3))
        N.append(np.tile(np.array(d, float), (n * 4, 1)))
        C.append(np.repeat(lin[idx[:, 0], idx[:, 1], idx[:, 2]], 4, axis=0))
    if not P: raise ValueError("면이 없음 — 좌표맵이 비어 있음")
    return np.concatenate(P), np.concatenate(N), np.concatenate(C).astype(np.float32)


def write_glb(path, P, N, C, name):
    """GLB 2.0 을 numpy 배열에서 직접 쓴다 — Blender 익스포터를 우회한다.
       이유: 4.2 익스포터는 COLOR_0 의 0번 코너를 항상 쓰레기값으로 쓰고(실측) 코너 순서를 재배치한다.
       직접 쓰면 float32 위치·법선·색이 그대로 들어가 순서가 고정되어 셀프체크를 엄격하게 할 수 있다.
       좌표계: Blender Z-up (x,y,z) → glTF Y-up (x, z, -y) (회전이라 감기 방향 유지)."""
    flip = np.array([1.0, 1.0, -1.0], np.float64)
    pos = np.ascontiguousarray(P[:, [0, 2, 1]] * flip, dtype=np.float32)
    nor = np.ascontiguousarray(N[:, [0, 2, 1]] * flip, dtype=np.float32)
    col = np.ascontiguousarray(C, dtype=np.float32)
    n_face = len(P) // 4
    tri = (np.arange(n_face, dtype=np.int64)[:, None] * 4 + np.array([[0, 1, 2, 0, 2, 3]], np.int64)).reshape(-1)
    idx = tri.astype(np.uint32)                      # 쿼드 (0,1,2,3) CCW → (0,1,2),(0,2,3)
    views, accessors, blobs, off = [], [], [], 0
    for arr, ctype, typ, target in ((pos, 5126, 'VEC3', 34962), (nor, 5126, 'VEC3', 34962),
                                    (col, 5126, 'VEC3', 34962), (idx, 5125, 'SCALAR', 34963)):
        b = arr.tobytes()
        assert len(b) % 4 == 0
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(b), "target": target})
        acc = {"bufferView": len(views) - 1, "componentType": ctype, "count": int(arr.shape[0]), "type": typ}
        if arr is pos:
            acc["min"] = [float(x) for x in pos.min(0)]; acc["max"] = [float(x) for x in pos.max(0)]
        accessors.append(acc); blobs.append(b); off += len(b)
    bin_data = b"".join(blobs)
    gltf = {
        "asset": {"version": "2.0", "generator": "voxelize-3d-model"},
        "scene": 0,
        "scenes": [{"name": name, "nodes": [0]}],
        "nodes": [{"name": name, "mesh": 0}],
        "meshes": [{"name": name, "primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "COLOR_0": 2},
                                                   "indices": 3, "material": 0}]}],
        # glTF 규격상 metallicFactor 기본값은 1(금속) → 환경광에 세탁된다. 여기선 0으로 명시한다.
        "materials": [{"name": "voxel", "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 0.62}}],
        "buffers": [{"byteLength": len(bin_data)}],
        "bufferViews": views,
        "accessors": accessors,
    }
    js = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    js += b" " * ((4 - len(js) % 4) % 4)            # JSON 청크는 공백으로 4바이트 정렬
    total = 12 + 8 + len(js) + 8 + len(bin_data)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(js), 0x4E4F534A)); f.write(js)
        f.write(struct.pack("<II", len(bin_data), 0x004E4942)); f.write(bin_data)


# ───────────────────────── VOX (MagicaVoxel) ─────────────────────────
def write_vox(path, occ, rgb8, shell_only=False):
    """좌표맵 → VOX 150. 축당 256 제한. 팔레트 255색 = 실제 쓰인 색(1번 = 최빈색), 유채색·무채색을 나눠 '가장 먼 색부터' 고른다.
       VOX 규격(ephtracy): "color [0-254] are mapped to palette index [1-255]", palette[i+1] = ReadRGBA().
       즉 색 번호 c 는 파일의 (c-1)번 항목이고, 0번 색(빈 복셀)은 파일 255번 자리에 투명으로 둔다."""
    if max(occ.shape) > 256: raise ValueError(f"축 크기 {max(occ.shape)} > 256 (MagicaVoxel 제한)")
    sel = shell(occ) if shell_only else occ
    cells = np.argwhere(sel)
    vidx, vpal = voxtxt.quantize_cover(occ, rgb8, 255, sel)
    assign = vidx[cells[:, 0], cells[:, 1], cells[:, 2]].astype(np.uint8)          # 색 번호 1..n
    err = float(np.abs(vpal[assign.astype(np.int64) - 1].astype(float) - rgb8[sel].astype(float)).mean()) if len(cells) else 0.0
    pal = np.zeros((256, 4), np.uint8)
    pal[:len(vpal), :3] = vpal; pal[:len(vpal), 3] = 255
    body = struct.pack('<i', len(cells)) + np.concatenate([cells.astype(np.uint8), assign[:, None]], axis=1).tobytes()
    children = (b'SIZE' + struct.pack('<ii', 12, 0) + struct.pack('<iii', *[int(n) for n in occ.shape])
                + b'XYZI' + struct.pack('<ii', len(body), 0) + body
                + b'RGBA' + struct.pack('<ii', 1024, 0) + pal.tobytes())
    with open(path, 'wb') as f:
        f.write(b'VOX ' + struct.pack('<i', 150) + b'MAIN' + struct.pack('<ii', 0, len(children)) + children)
    return dict(palette=int(len(vpal)), color_error=round(err, 3), voxels=int(len(cells)), shell_only=bool(shell_only))


# ───────────────────────── VOXTXT (텍스트) · 뷰어 ─────────────────────────
def write_txt(npz_path, path, k=9, view=True, name=None, attribution=None):
    """좌표맵 아카이브 → 텍스트 복셀. 출처 표기(CC-BY 등)는 아카이브 옆의 <stem>_voxel.attribution.txt 에서 읽고,
       attribution 을 주면 그 텍스트를 대신 쓴다(셀프체크가 기존 텍스트의 출처 줄로 재생성할 때)."""
    stem = npz_path[:-len('_voxel.npz')] if npz_path.endswith('_voxel.npz') else npz_path
    apath = stem + '_voxel.attribution.txt'
    if attribution is None: attribution = open(apath, encoding='utf-8').read() if os.path.isfile(apath) else None
    text, info = voxtxt.export(npz_path, k=k, view=view, name=name, attribution=attribution)
    voxtxt.write_txt(path, text)
    return text, info


def write_viewer(path, glb_name, title, occ, n_faces):
    """three.js 뷰어(IBL + 소프트 섀도우). GLB 는 브라우저가 캐시하므로 로더가 매번 새로 받는다."""
    tpl = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'viewer_template.html')
    if not os.path.isfile(tpl): return False
    html = open(tpl, encoding='utf-8').read()
    W, L, H = occ.shape
    sub = f"솔리드 {int(occ.sum()):,} · 서피스 {int(shell(occ).sum()):,} 복셀 · {n_faces:,}면 · {W}×{L}×{H}"
    for k, v in (('__GLB__', glb_name), ('__TITLE__', title), ('__SUB__', sub)):
        html = html.replace(k, v)
    with open(path, 'w', encoding='utf-8') as f: f.write(html)
    return True


# ───────────────────────── 한 방 실행 ─────────────────────────
def run(npz_path, out_dir=None, glb=True, vox=True, vox_shell=False, text=None, text_view=True, viewer=True, log=None,
        text_attribution=None):
    """좌표맵 아카이브 하나에서 출력을 만든다. 반환: 경로 사전(glb·vox·txt·viewer, 없는 것은 None) + 정보."""
    occ, rgb8, meta = load(npz_path)
    base = os.path.basename(npz_path)
    stem = base[:-len('_voxel.npz')] if base.endswith('_voxel.npz') else os.path.splitext(base)[0]
    name = str(meta.get('stem') or stem)
    out_dir = out_dir or os.path.dirname(os.path.abspath(npz_path))
    os.makedirs(out_dir, exist_ok=True)
    R = dict(npz=npz_path, glb=None, vox=None, txt=None, viewer=None, faces=0, vox_info=None, txt_info=None)
    W, L, H = [int(n) for n in occ.shape]
    if glb or viewer:
        vox_m = float(meta.get('voxel_size') or 0)
        if vox_m <= 0: raise ValueError("아카이브 meta 에 voxel_size 가 없음 — 좌표맵 크기를 알 수 없어 GLB 를 만들 수 없다")
        P, N, C = face_arrays(occ, rgb8, vox_m)
        R['faces'] = len(P) // 4
        if glb:
            R['glb'] = os.path.join(out_dir, f"{stem}_voxel.glb")
            write_glb(R['glb'], P, N, C, name)
    if vox:
        try:
            R['vox'] = os.path.join(out_dir, f"{stem}_voxel.vox")
            R['vox_info'] = write_vox(R['vox'], occ, rgb8, shell_only=vox_shell)
        except ValueError as e:
            R['vox'] = None
            if log: log(f"VOX 생략: {e}")
    if text:
        R['txt'] = os.path.join(out_dir, f"{stem}_voxel.txt")
        txt, tinfo = write_txt(npz_path, R['txt'], k=text, view=text_view, name=name, attribution=text_attribution)
        R['txt_info'] = dict(colors=len(tinfo['pal']), chars=len(txt), lines=txt.count('\n'), k=int(text),
                             mean_color_error=round(tinfo['err'], 2),
                             palette=["#%02X%02X%02X %d" % (*map(int, c), int(n)) for c, n in zip(tinfo['pal'], tinfo['counts'])])
    if viewer:
        R['viewer'] = os.path.join(out_dir, "viewer.html")
        if not write_viewer(R['viewer'], os.path.basename(R['glb'] or f"{stem}_voxel.glb"), name, occ, R['faces']):
            R['viewer'] = None
    if log:
        if R['vox_info']: log(f"VOX: 팔레트 {R['vox_info']['palette']}개(실제 색, 1번=최빈색), 색 평균 오차 {R['vox_info']['color_error']:.2f}/255")
        if R['txt_info']: log(f"텍스트 복셀: {W}×{L}×{H}, 색 {R['txt_info']['colors']}개, {R['txt_info']['chars']:,}자 — {R['txt']}")
    return R


def main():
    ap = argparse.ArgumentParser(description='좌표맵 아카이브(NPZ) → GLB · VOX · 텍스트 · 뷰어 (Blender 불필요)')
    ap.add_argument('npz', help='<name>_voxel.npz')
    ap.add_argument('--out', help='출력 폴더 (기본: 아카이브 옆)')
    ap.add_argument('--no-glb', action='store_true', help='GLB 생략')
    ap.add_argument('--no-vox', action='store_true', help='VOX 생략')
    ap.add_argument('--vox-shell', action='store_true', help='VOX 를 겉면 복셀만으로 저장(편집용, 가벼움)')
    ap.add_argument('--text', nargs='?', const=9, type=int, default=None, metavar='K',
                    help='텍스트 복셀(VOXTXT)도 만든다 — 채팅 복붙용, 0=빈칸·1~K=팔레트 색 (K 기본 9, 최대 35)')
    ap.add_argument('--text-no-view', action='store_true', help='텍스트에서 VIEW side 미리보기 줄을 뺀다')
    ap.add_argument('--no-viewer', action='store_true', help='three.js 뷰어 생략')
    a = ap.parse_args()
    t = time.time()
    try:
        R = run(a.npz, out_dir=a.out, glb=not a.no_glb, vox=not a.no_vox, vox_shell=a.vox_shell, text=a.text,
                text_view=not a.text_no_view, viewer=not a.no_viewer, log=print)
    except ValueError as e:
        raise SystemExit(f"[derive] 오류: {e}")          # 종료 코드 1
    if R['txt_info']:
        print("팔레트(빈도순): " + "  ".join(R['txt_info']['palette']))
    made = ", ".join(os.path.basename(p) for p in (R['glb'], R['vox'], R['txt'], R['viewer']) if p) or "출력 없음"
    print(f"[derive] {time.time()-t:.2f}s  좌표맵 {os.path.abspath(a.npz)} → {made}")
    import selfcheck
    res = selfcheck.check(a.npz, log=print)
    sys.exit(0 if selfcheck.passed(res) else 1)


if __name__ == '__main__':
    main()
