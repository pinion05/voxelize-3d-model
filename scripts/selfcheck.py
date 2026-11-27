#!/usr/bin/env python3
"""voxelize 산출물 교차 검증(셀프체크) — Blender 불필요, numpy만 필요.

"썼다"가 아니라 "읽힌다"를 확인한다. 참조는 NPZ(3차원 배열: occ, rgb, meta)이고,
GLB와 VOX를 다시 읽어 그 배열에서 다시 계산한 기대값과 맞는지 본다.
voxelize.py가 매 실행 끝에서 자동으로 부른다.

GLB 검증: 정점 = 면×4 · 삼각형 = 면×2 · 위치·법선·정점색이 기대값과 순서대로 일치.
          (다른 도구가 만든 GLB처럼 순서가 다르면 정렬 비교로 판정하고 detail 에 표시)
VOX 검증: 크기 · 복셀 집합(솔리드 또는 겉면) · 팔레트 색 — 공식 관례 colorIndex c → RGBA (c-1)번 항목, 색 번호 0 금지,
          복셀마다 색 번호가 자기 색의 최근접 팔레트(같은 묶음 안)여야 함
VOXTXT 검증(파일이 있을 때): 되읽은 점유 = NPZ · 모든 칸이 자기 색의 최근접 팔레트 번호
재생성 검증(출력이 있을 때): 아카이브에서 GLB·VOX·텍스트를 다시 만들어 기존 파일과 바이트 단위로 비교 (derive.py)

사용:
  python3 selfcheck.py model_voxel.npz [more.npz ...]   # 통과 시 종료코드 0, 실패 1
"""
import sys, os, json, struct, argparse
import numpy as np

DIRS = [(-1,0,0), (1,0,0), (0,-1,0), (0,1,0), (0,0,-1), (0,0,1)]
VOX_ERR_MAX = 3.0     # VOX 팔레트 평균 색 오차의 거친 상한 (/255) — 모델마다 고유색 수가 달라 절대 기준이 아니다.
                      # 실측: 포르쉐(고유색 2,373종) 0.41~0.60 · 치타(사진 텍스처 8,618종→255색) 2.06 — 묶음을 안 나눈 k-평균 참조가 1.44 라
                      # 양자화의 본질적 한계에 가깝다. 팔레트 관례 버그(옛 기록기)는 이보다 훨씬 크게 나온다(포르쉐에서 4.15~5.39).
                      # 관례 버그를 잡는 주 검사는 복셀별 최근접 검사(VOX_VIOL_MAX)다.
VOX_VIOL_MAX = 0      # VOX: 모든 복셀이 자기 묶음 안의 최근접 팔레트 번호여야 함(정수 연산이라 여유 불필요)
TXT_VIOL_MAX = 0      # 텍스트 복셀: 모든 칸이 자기 색의 최근접 팔레트 번호여야 함(정수 연산이라 여유 불필요)
# voxelize.py 의 FACE_CORNERS 와 같아야 한다 (두 파일에서 시작 시 법선을 검증).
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
import derive                                     # 아카이브 → 출력. 면 테이블이 한쪽에서만 바뀌지 않게 서로 대조한다
assert derive.DIRS == DIRS and derive.FACE_CORNERS == FACE_CORNERS, "selfcheck 와 derive 의 면 테이블이 다름"

def dist2(C, P):
    """정수색 (n,3)·(m,3) 의 제곱거리 (n,m). |c|²+|p|²−2c·p 를 float64 행렬곱으로 구한다.
       곱·합이 모두 3×255² = 195,075 이하의 정수라 float64 에서 오차 없이 정확하다(모듈 로드 때 int64 전수 계산과 대조)."""
    C = np.asarray(C, np.float64); P = np.asarray(P, np.float64)
    return (C * C).sum(1)[:, None] + (P * P).sum(1)[None, :] - 2.0 * (C @ P.T)

def _check_dist2():
    g = np.arange(256, dtype=np.int64)
    C = np.stack(np.meshgrid(g[::3], g[::5], g[::7], indexing="ij"), -1).reshape(-1, 3)
    P = np.array([[0, 0, 0], [255, 255, 255], [128, 127, 3], [200, 1, 99], [5, 5, 5], [250, 128, 128]], np.int64)
    brute = ((C[:, None, :].astype(np.int64) - P[None, :, :]) ** 2).sum(2)
    assert np.array_equal(dist2(C, P), brute), "dist2 가 정수 전수 계산과 다름"
_check_dist2()

CT = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
NCOMP = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}

def nb(a, d, fill=False):
    p = np.pad(a, 1, mode='constant', constant_values=fill)
    sl = tuple(slice(1 + d[i], 1 + d[i] + a.shape[i]) for i in range(3))
    return p[sl]

def lin2srgb(c): return np.where(c <= 0.0031308, c*12.92, 1.055*np.maximum(c, 0)**(1/2.4) - 0.055)

def _read_glb(path):
    data = open(path, 'rb').read()
    if data[:4] != b'glTF': raise ValueError("GLB 매직 아님")
    magic, ver, total = struct.unpack_from('<III', data, 0)
    if ver != 2: raise ValueError(f"glTF 버전 {ver}")
    if total != len(data): raise ValueError(f"헤더 길이 {total} ≠ 파일 {len(data)}")
    clen, ctype = struct.unpack_from('<II', data, 12)
    if ctype != 0x4E4F534A: raise ValueError("첫 청크가 JSON 이 아님")
    js = json.loads(data[20:20+clen])
    off = 20 + clen
    blen, btype = struct.unpack_from('<II', data, off)
    if btype != 0x004E4942: raise ValueError("BIN 청크 없음")
    bin_data = data[off+8: off+8+blen]
    if js['buffers'][0].get('uri'): raise ValueError("외부 버퍼(uri)는 지원하지 않음")
    prims = js['meshes'][0]['primitives']
    if len(prims) != 1: raise ValueError(f"프리미티브 {len(prims)}개 (복셀 메시는 1개여야 함)")
    at = prims[0]['attributes']
    def read(ai):
        acc = js['accessors'][ai]; bv = js['bufferViews'][acc['bufferView']]
        o = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
        dt = np.dtype(CT[acc['componentType']]).newbyteorder('<')
        n = acc['count'] * NCOMP[acc['type']]
        arr = np.frombuffer(bin_data, dt, n, o).reshape(acc['count'], NCOMP[acc['type']]).astype(np.float64)
        if acc.get('normalized') and acc['componentType'] != 5126:
            info = np.iinfo(CT[acc['componentType']]); arr = arr / info.max
        return arr
    pos = read(at['POSITION']); nor = read(at['NORMAL']); col = read(at['COLOR_0'])[:, :3]
    idx = read(prims[0]['indices']).astype(np.int64).reshape(-1)
    return pos, nor, col, idx

def _read_vox(path):
    vd = open(path, 'rb').read()
    if vd[:4] != b'VOX ': raise ValueError("VOX 매직 아님")
    i = 20; end = 20 + struct.unpack_from('<i', vd, 16)[0]
    size = None; vox = None; pal = None
    while i + 12 <= min(end, len(vd)):
        cid = vd[i:i+4]; cs, cch = struct.unpack_from('<ii', vd, i+4); body = vd[i+12:i+12+cs]
        if cid == b'SIZE': size = struct.unpack('<iii', body)
        elif cid == b'XYZI':
            nv = struct.unpack_from('<i', body, 0)[0]
            vox = np.frombuffer(body, np.uint8, 4*nv, 4).reshape(nv, 4)
        elif cid == b'RGBA': pal = np.frombuffer(body, np.uint8, 1024, 0).reshape(256, 4)
        i += 12 + cs + cch
    if size is None or vox is None or pal is None: raise ValueError("SIZE/XYZI/RGBA 청크 누락")
    return size, vox, pal

def check(npz_path, log=print):
    """npz 하나에 대해 GLB·VOX·NPZ 를 검증. {'npz','glb','vox': bool|None, '*_detail': str} 반환."""
    res = {'npz': False, 'glb': False, 'vox': None}
    vox_shell_seen = False; parsed = None; text_has_view = True; src_lines = None
    stem = npz_path[:-len('_voxel.npz')] if npz_path.endswith('_voxel.npz') else npz_path
    glb = stem + '_voxel.glb'; vox = stem + '_voxel.vox'
    try:
        d = np.load(npz_path, allow_pickle=False)
        occ = d['occ'].astype(bool); rgb8 = d['rgb']
        if occ.ndim != 3 or rgb8.shape != occ.shape + (3,) or rgb8.dtype != np.uint8:
            raise ValueError(f"형상/타입 이상: occ {occ.shape}, rgb {rgb8.shape} {rgb8.dtype}")
        meta = json.loads(str(d['meta'])) if 'meta' in d else {}
        res['npz'] = True; res['npz_detail'] = f"격자 {occ.shape}, 솔리드 {int(occ.sum()):,}"
    except Exception as e:
        res['npz_detail'] = f"{type(e).__name__}: {e}"
        if log: log(f"셀프체크 NPZ: ⚠ 실패 — {res['npz_detail']}")
        return res
    Nx, Ny, Nz = occ.shape
    exposed_any = occ & ~np.logical_and.reduce([nb(occ, dd) for dd in DIRS])
    parts = [np.argwhere(occ & ~nb(occ, dd)) for dd in DIRS]          # 면 순서 = DIRS 순 (voxelize.py 와 동일)
    n_faces = sum(len(p) for p in parts)
    face_rgb = np.concatenate([rgb8[p[:, 0], p[:, 1], p[:, 2]] for p in parts])
    corner_exp = np.repeat(face_rgb.astype(np.float64) / 255, 4, axis=0)

    # GLB (없으면 건너뜀 — 좌표맵 아카이브만 있거나 텍스트만 있는 상태는 정상이다: --map-only / --from-map)
    if not os.path.isfile(glb):
        res['glb'] = None; res['glb_detail'] = "없음"
    else:
        try:
            vs = float(meta.get('voxel_size') or 0)
            pos, nor, col, idx = _read_glb(glb)
            n_pos = len(pos)
            if not ((n_pos == 4*n_faces == len(col)) and (len(idx) == 6*n_faces)):
                raise ValueError(f"정점 {n_pos:,}·삼각형 {len(idx)//3:,}가 기대값(면 {n_faces:,}의 4배·2배)과 다름 — 다른 모델이나 다른 버전의 GLB")
            cerr = float(np.abs(lin2srgb(col) - corner_exp).max())
            ordered = cerr < 0.0041                                   # rgb8 반올림(0.5/255) 여유
            cerr_s = float(np.abs(np.sort(lin2srgb(col), axis=0) - np.sort(corner_exp, axis=0)).max()) if not ordered else cerr
            perr = None
            if vs:
                origin = np.array(occ.shape, float) / 2
                cs = np.concatenate([p[:, None, :] + np.array(FACE_CORNERS[dd], np.int64)[None] for p, dd in zip(parts, DIRS)])
                P = ((cs - origin) * vs).reshape(-1, 3)[:, [0, 2, 1]] * np.array([1, 1, -1])      # Blender Z-up → glTF Y-up
                N = np.concatenate([np.tile([dd[0], dd[2], -dd[1]], (len(p)*4, 1)) for p, dd in zip(parts, DIRS)])
                perr = float(np.abs(pos - P).max()); nerr = float(np.abs(nor - N).max())
            geom_ok = True if perr is None else (perr < 1e-4 * max(vs, 1e-6) and nerr < 1e-6)
            res['glb'] = bool(ordered and geom_ok)
            extra = "" if perr is None else f", 위치 최대 오차 {perr:.2e}, 법선 {nerr:.1e}"
            mode = "순서 일치" if ordered else f"순서 다름(정렬 비교 오차 {cerr_s*255:.2f}/255)"
            res['glb_detail'] = (f"정점 {n_pos:,}=면×4, 삼각형 {len(idx)//3:,}=면×2 (기대 면 {n_faces:,}), "
                                 f"정점색 최대 오차 {cerr*255:.2f}/255 ({mode}){extra}")
        except Exception as e:
            res['glb'] = False; res['glb_detail'] = f"{type(e).__name__}: {e}"

    # VOX: MagicaVoxel 공식 규격(ephtracy "color [0-254] are mapped to palette index [1-255]")은
    #      colorIndex c → RGBA (c-1)번 항목. c=0 은 빈 복셀이라 파일에 있으면 안 된다.
    if os.path.isfile(vox):
        try:
            size, vb, pal = _read_vox(vox)
            vi = vb[:, :3].astype(np.int64); ci = vb[:, 3].astype(np.int64)
            chk = np.zeros_like(occ); chk[vi[:, 0], vi[:, 1], vi[:, 2]] = True
            vox_shell_seen = len(vi) != int(occ.sum())
            want = occ if len(vi) == int(occ.sum()) else exposed_any     # 기본은 솔리드, --vox-shell 이면 겉면
            same = np.array_equal(chk, want)
            if ci.min() < 1 or ci.max() > 255: raise ValueError(f"색 번호 범위 {ci.min()}..{ci.max()} (1..255 이어야 함, 0=빈 복셀)")
            pcol = pal[ci - 1]                                               # 공식 관례: (c-1)번 항목
            if int(pcol[:, 3].min()) != 255: raise ValueError("쓰인 팔레트 항목의 알파가 255 가 아님")
            true = rgb8[vi[:, 0], vi[:, 1], vi[:, 2]].astype(np.int64)
            verr = float(np.abs(pcol[:, :3].astype(np.int64) - true).mean())
            n_used = len(set(ci.tolist()))
            # 복셀마다: 자기 팔레트 색이 '같은 묶음(유채색/무채색) 항목' 중 최근접이어야 한다(정수 → 어긋남 0).
            # 평균 오차만 보면 14만 개 중 몇 개 바뀐 것은 흡수된다(실측: 복셀 4개 교환을 못 잡았다).
            # 거리는 고유색마다만 계산하고(수천 × 255) 복셀은 조회한다.
            import voxtxt
            valid = pal[:, 3] == 255
            pos = np.cumsum(valid) - 1                                     # 색 번호-1 → 유효 항목 위치
            Pv = pal[valid, :3].astype(np.int64)
            g_p = voxtxt.is_chromatic(Pv)[None, :]
            BIG = np.iinfo(np.int64).max // 4                            # 다른 묶음의 항목은 비교에서 제외
            ucol, uinv = np.unique(true, axis=0, return_inverse=True); uinv = uinv.ravel()
            dist = np.where(voxtxt.is_chromatic(ucol)[:, None] == g_p, dist2(ucol, Pv), BIG)
            own = dist[uinv, pos[ci - 1]]; dmin = dist.min(1)[uinv]
            wrong = int((own > dmin).sum()); viol = int(round((own - dmin).max()))
            if viol > VOX_VIOL_MAX: raise ValueError(f"팔레트 번호가 색과 안 맞는 복셀 {wrong:,}개 (최대 어긋남 {viol})")
            res['vox'] = bool(tuple(size) == (Nx, Ny, Nz) and same and verr < VOX_ERR_MAX and viol <= VOX_VIOL_MAX)
            res['vox_detail'] = (f"크기 {size} (기대 {(Nx, Ny, Nz)}), 복셀 {len(vi):,} 일치 {same}, "
                                 f"팔레트 {n_used}색, 평균 색 오차 {verr:.2f}/255, 복셀별 색 번호 어긋남 {wrong}개 (공식 관례 c→(c-1)번 항목)")
        except Exception as e:
            res['vox'] = False; res['vox_detail'] = f"{type(e).__name__}: {e}"

    # VOXTXT: 있으면 검증. 되읽은 점유는 NPZ 와 같아야 하고, 모든 복셀은 자기 색에서 가장 가까운 팔레트 칸을 가리켜야 한다.
    txt = stem + '_voxel.txt'
    if os.path.isfile(txt):
        try:
            import voxtxt
            p = voxtxt.loads(open(txt, encoding='utf-8').read())
            raw = open(txt, encoding='utf-8').read()
            parsed = p; text_has_view = "\nVIEW " in "\n" + raw
            src_lines = [l[len("# 출처: "):].strip() for l in raw.splitlines() if l.startswith("# 출처: ")]   # 기존 텍스트에 박힌 출처
            if p['idx'].shape != occ.shape: raise ValueError(f"격자 {p['idx'].shape} ≠ NPZ {(Nx, Ny, Nz)}")
            same = np.array_equal(p['idx'] > 0, occ)
            if not same: raise ValueError(f"점유 불일치 {int((p['idx'] > 0).__xor__(occ).sum()):,}칸")
            ii = p['idx'][occ].astype(np.int64) - 1
            if int(ii.min()) < 0 or int(ii.max()) >= len(p['pal']): raise ValueError("팔레트 번호 범위 초과")
            flat = rgb8[occ].astype(np.int64); P = p['pal'].astype(np.int64)
            same = voxtxt.is_chromatic(flat)[:, None] == voxtxt.is_chromatic(P)[None, :]
            if not same.any(1).all(): raise ValueError("복셀 색 묶음(유채색/무채색)에 해당하는 팔레트 색이 없음")
            dist = ((flat[:, None, :] - P[None, :, :]) ** 2).sum(2)          # 정수 연산: 각 복셀 ↔ 팔레트 색 제곱거리
            dist = np.where(same, dist, np.iinfo(np.int64).max // 4)        # 다른 묶음의 항목은 비교에서 제외
            viol = int((dist[np.arange(len(dist)), ii] - dist.min(1)).max())  # 칸마다 (자기 항목까지 거리 − 자기 묶음 최근접 거리)
            cerr = float(np.abs(P[ii] - flat).mean())
            used = len(set(np.unique(p['idx']).tolist()) - {0})
            if viol > TXT_VIOL_MAX: raise ValueError(f"팔레트 번호가 색과 안 맞는 칸 {int((dist[np.arange(len(dist)), ii] > dist.min(1)).sum()):,}개 (최대 어긋남 {viol})")
            res['txt'] = True
            res['txt_detail'] = (f"격자 {Nx}×{Ny}×{Nz} 일치, 팔레트 {len(P)}개(사용 {used}), "
                                 f"평균 색차 {cerr:.2f}/255, 되읽기 왕복 일치")
        except Exception as e:
            res['txt'] = False; res['txt_detail'] = f"{type(e).__name__}: {e}"

    # 재생성 일치: 아카이브만으로 GLB·VOX·텍스트를 다시 만들어 바이트 단위로 비교 — "출력 = f(아카이브)" 인지 본다.
    # 좌표맵이 실체이므로, 어떤 출력도 아카이브에서 다시 만들면 글자·바이트까지 같아야 한다.
    # 다르면 옛 규칙으로 만든 출력이거나 손상된 것 → `voxelize.sh --from-map <npz>` 로 몇 초 만에 재생성.
    outs = {k: p for k, p in (('glb', glb), ('vox', vox if os.path.isfile(vox) else None), ('txt', txt if os.path.isfile(txt) else None))
            if p and os.path.isfile(p)}
    if outs:
        import tempfile
        try:
            with tempfile.TemporaryDirectory(prefix='voxmap-regen-') as td:
                R = derive.run(npz_path, out_dir=td, glb='glb' in outs, vox='vox' in outs, vox_shell=vox_shell_seen,
                               text=((parsed['k'] or len(parsed['pal'])) if parsed else None), text_view=text_has_view, viewer=False,
                               text_attribution=("\n".join(src_lines) if src_lines is not None else None))   # 출처 줄은 기존 텍스트 것을 그대로
                diff = [k.upper() for k, p in outs.items() if open(p, 'rb').read() != open(R[k], 'rb').read()]
            res['regen'] = not diff
            res['regen_detail'] = ("+".join(k.upper() for k in outs) + " 을(를) 아카이브에서 다시 만들어 비교 → 바이트 일치") if not diff else (
                f"{', '.join(diff)} 이(가) 아카이브에서 다시 만든 것과 다름 — 옛 규칙의 출력이거나 손상됨. "
                f"`voxelize.sh --from-map {os.path.basename(npz_path)}` 으로 재생성")
        except Exception as e:
            res['regen'] = False; res['regen_detail'] = f"{type(e).__name__}: {e}"

    if log:
        for k in ('npz', 'glb', 'vox', 'txt', 'regen'):
            if k in res and (res[k] is not None or k + '_detail' in res):
                log(f"셀프체크 {k.upper()}: {'✓' if res[k] else ('—' if res[k] is None else '⚠ 실패')} — {res.get(k+'_detail', '')}")
    return res

def passed(res):
    return bool(res.get('npz') and res.get('glb') in (True, None) and res.get('vox') in (True, None)
                and res.get('txt') in (True, None) and res.get('regen') in (True, None))

def main():
    ap = argparse.ArgumentParser(description='voxelize 산출물 교차 검증')
    ap.add_argument('npz', nargs='+', help='<name>_voxel.npz (GLB·VOX는 같은 stem 옆에 있어야 함)')
    a = ap.parse_args()
    bad = sum(0 if passed(check(p)) else 1 for p in a.npz)
    sys.exit(1 if bad else 0)

if __name__ == '__main__':
    main()
