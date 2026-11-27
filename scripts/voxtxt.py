#!/usr/bin/env python3
"""복셀 배열(NPZ) ↔ 텍스트(VOXTXT) — 채팅창에 복붙해 공유하는 사람이 읽을 수 있는 3차원 배열.

한 칸 = 한 글자. 0 = 빈칸, 1~n = 팔레트 색(1 = 가장 많이 쓴 색). 무작위 요소가 없다.

내보내기:  python3 voxtxt.py export model_voxel.npz [--colors 9] [--out 파일] [--no-view]
되읽기:    python3 voxtxt.py import model_voxel.txt [--out model_voxel.npz]   # 복원 후 NPZ 로 저장
검증:      python3 voxtxt.py check  model_voxel.txt                            # 규칙 + 되읽기 왕복

포맷 (VOXTXT 1) — 자세한 설명은 references/voxtxt-format.md
  VOXTXT 1 <이름> <W> <L> <H> [K]   W=폭(x) L=길이(y) H=높이(z) 칸 수. 이름에 공백 없음.
                                    K(선택)=팔레트 상한 — 실제 색 수는 PAL 줄. 있으면 아카이브에서 글자까지 같게 재생성할 수 있다
  PAL <n> <#RRGGBB> × n              색 1..n
  # 주석                            맨 앞이 # 인 줄은 무시 (사람·출처 표기용)
  VIEW side                         (선택) 옆에서 본 모양: H줄 × L글자, 위가 지붕, 왼쪽이 앞
  Z <k>                             k층 (0=바닥). 이어서 W줄 × L글자: 위에서 본 모양
                                    줄 = x(위→아래 0..W-1), 글자 위치 = y(왼→오른 0..L-1, 앞이 왼쪽)
"""
import sys, os, re, json, argparse
import numpy as np

CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MAX_COLORS = len(CHARS) - 1            # 0 은 빈칸이라 색은 최대 35개


# ───────────────────────── 팔레트 (색 → 인덱스) ─────────────────────────
def _weighted_counts(flat):
    """복셀색 (N,3) int → (고유색 U, 역매핑 inv, 빈도 cnt). 고유색은 사전순이라 결정론적."""
    uniq, inv, cnt = np.unique(flat, axis=0, return_inverse=True, return_counts=True)
    return uniq, inv.ravel(), cnt


def _order_by_population(pal, pop):
    """팔레트를 사용 빈도 내림차순으로(동점은 먼저 있던 순서) → (pal, 순서 배열)."""
    order = np.argsort(-pop, kind="stable")
    order = order[pop[order] > 0]
    return pal[order], order


def kmeans_palette(colors, weights, k, iters=200):
    """결정론적 k-평균(sRGB 공간). 초기 중심 = 최빈색 + 최원점 순(farthest-first)이라
       희귀하지만 뚜렷한 색(인디케이터 등)이 먼저 확보되고, 무작위 요소가 없다."""
    colors = np.asarray(colors, np.float64); w = np.asarray(weights, np.float64)
    M = len(colors); k = min(k, M)
    chosen = [int(np.argmax(w))]
    d2 = ((colors - colors[chosen[0]]) ** 2).sum(1)
    while len(chosen) < k:
        nxt = int(np.argmax(d2)); chosen.append(nxt)
        d2 = np.minimum(d2, ((colors - colors[nxt]) ** 2).sum(1))
    C = colors[chosen].copy()
    assign = np.full(M, -1)
    for _ in range(iters):
        dist = ((colors[:, None, :] - C[None, :, :]) ** 2).sum(2)
        new = dist.argmin(1)
        if np.array_equal(new, assign): break
        assign = new
        for j in range(k):
            m = assign == j
            if w[m].sum() > 0: C[j] = (colors[m] * w[m, None]).sum(0) / w[m].sum()
    return C, assign


SAT_MIN = 0.25        # 채도(HSV S) 하한
CHROMA_MIN = 10       # 절대 색차(max−min, 0~255) 하한. 채도만 보면 어두운 색은 반올림 잡음만으로 '유채색'이 된다
                      # (실측: 뒷유리 (9,12,12) 8,526복셀이 S=0.25 로 걸려 유채색 묶음이 검정 잡음이 되고 k-평균 중심은 무채색이 됨)

def _saturation(colors):
    """HSV 채도 S = (최대−최소)/최대, 0..1. 검정(최대 0)은 0."""
    c = np.asarray(colors, np.float64)
    mx = c.max(1)
    return np.where(mx > 0, (mx - c.min(1)) / np.maximum(mx, 1e-12), 0.0)

def is_chromatic(colors, sat_min=SAT_MIN):
    """유채색 판정: 채도 ≥ sat_min 이면서 절대 색차 ≥ CHROMA_MIN. 팔레트 묶음과 셀프체크이 같은 함수를 쓴다."""
    c = np.asarray(colors, np.int64).reshape(-1, 3)
    return (_saturation(c) >= sat_min) & ((c.max(1) - c.min(1)) >= CHROMA_MIN)


def quantize(occ, rgb8, k, sat_min=SAT_MIN):
    """복셀 색을 k개 팔레트로 묶어 (인덱스 배열(0=빈칸) uint8, 팔레트 uint8 (n,3), 평균 색차, 색별 복셀 수).
       1) 유채색(채도 ≥ sat_min)과 무채색을 따로 k-평균 — 뒷등·인디케이터 같은 적은 유채색이 회색 클러스터에
          삼켜지지 않는다(실측: res 24 를 한 묶음으로 묶으면 복셀 1개짜리 빨강이 회색으로 바뀌었다).
          유채색 몫은 복셀 비율에 비례, 최소 1칸. 중심 초기화는 최빈색 + 최원점 순이라 무작위가 없다.
       2) 중심을 정수 색으로 반올림 → 최종 할당은 자기 묶음의 팔레트에서의 최근접색(정수 연산, 동점은 낮은 번호).
          묶음끼리는 섞이지 않는다 — 한 묶음으로 최근접을 다시 하면 중립 회색이 갈색 중심에 붙는다(실측).
          → 실수 오차가 결과를 바꿀 수 없다. 1번 = 가장 많은 색."""
    flat = rgb8[occ].astype(np.int64)
    if k < 1 or k > MAX_COLORS: raise ValueError(f"색 수는 1~{MAX_COLORS}")
    uniq, inv, cnt = _weighted_counts(flat)
    ch = is_chromatic(uniq, sat_min)
    if not ch.any(): kc = 0
    elif ch.all(): kc = k
    else: kc = int(min(max(1, round(k * cnt[ch].sum() / cnt.sum())), k - 1))
    groups = []; near = np.empty(len(uniq), np.int64); off = 0
    for mask, kk, want in ((~ch, k - kc, False), (ch, kc, True)):      # 무채색 묶음 → 유채색 묶음 (want = 그 묶음의 유채색 여부)
        if kk > 0 and mask.any():
            C, asg = kmeans_palette(uniq[mask], cnt[mask], kk)
            C = np.round(C).astype(np.int64)
            for j in range(len(C)):                                  # 반올림한 중심이 묶음을 벗어나면(유채색↔무채색) 그 군의 최빈 실제 색으로
                if is_chromatic(C[j:j + 1], sat_min)[0] != want:
                    m = asg == j
                    if m.any(): C[j] = uniq[mask][m][np.argmax(cnt[mask][m])]
            C = np.unique(C, axis=0)                                 # 같은 색이 된 중심은 하나로
            near[mask] = _nearest(uniq[mask], C) + off               # 자기 묶음 안에서만 최근접 (묶음끼리 섞이지 않는다)
            groups.append(C); off += len(C)
    centers = np.concatenate(groups)
    pal, order = _order_by_population(centers, np.bincount(near, weights=cnt, minlength=len(centers)))
    remap = np.zeros(len(order), np.int64); remap[order] = np.arange(len(order))
    near = remap[near]                                                  # → 팔레트 번호 - 1 (빈도순)
    idx = np.zeros(occ.shape, np.uint8)
    idx[occ] = (near[inv] + 1).astype(np.uint8)
    err = float(np.abs(pal[near] - uniq).sum(1).__mul__(cnt).sum() / max(1, cnt.sum()) / 3)
    return idx, pal.astype(np.uint8), err, np.bincount(near, weights=cnt, minlength=len(pal)).astype(np.int64)


def _farthest_first(colors, weights, k):
    """k-센터(최원점 순): 첫 색 = 최빈색, 다음은 이미 고른 색에서 가장 먼 실제 색. 무작위 없음(동점은 낮은 번호).
       고른 뒤 모든 색이 어떤 팔레트 색의 k-센터 반경 안에 들어온다 → 먼 색으로 튀는 복셀이 없다.
       실측(포르쉐 r128, 무채색 2,991종→223칸·유채색 634종→32칸): 빈도 상위는 최대 오차 71·80, 이 방식은 4·14."""
    C = np.asarray(colors, np.int64); w = np.asarray(weights, np.int64)
    k = min(k, len(C))
    chosen = [int(np.argmax(w))]
    d = ((C - C[chosen[0]]) ** 2).sum(1)                        # 정수 연산
    for _ in range(k - 1):
        n = int(np.argmax(d)); chosen.append(n)
        d = np.minimum(d, ((C - C[n]) ** 2).sum(1))
    return C[chosen]


def quantize_cover(occ, rgb8, k=255, sel=None, chrom_min=32):
    """VOX 등 255색 한도용 팔레트. 팔레트 색은 실제 쓰인 색이고 1번 = 가장 많은 색.
       유채색·무채색을 나눠 몫을 배분하고 각 묶음에서 _farthest_first 로 고른다:
         유채색 몫 = min(유채색 종수, max(min(chrom_min, 종수), 비율 몫), k-1)  — 적어도 다양성만큼은 확보
       할당은 자기 묶음 안에서만 최근접(정수 연산). quantize(텍스트, 소수 k)는 평균 오차를 줄이는 k-평균,
       이쪽은 칸이 많으니 최악의 색 어긋남을 묶는다.
       반환: (인덱스 배열(0=빈칸) uint8, 팔레트 uint8 (n,3)). sel 로 복셀 부분집합 지정 가능."""
    m = occ if sel is None else sel
    uniq, inv, cnt = _weighted_counts(rgb8[m].astype(np.int64))
    ch = is_chromatic(uniq)
    n_ch = int(ch.sum())
    if n_ch == 0: nc = 0
    elif n_ch == len(uniq): nc = k
    else:
        nc = int(min(n_ch, max(min(chrom_min, n_ch), round(k * cnt[ch].sum() / cnt.sum())), k - 1))
    parts = []; pos = np.empty(len(uniq), np.int64); off = 0
    for mask, kk in ((~ch, k - nc), (ch, nc)):                          # 무채색 묶음 → 유채색 묶음
        if kk > 0 and mask.any():
            P = _farthest_first(uniq[mask], cnt[mask], kk)
            pos[mask] = _nearest(uniq[mask], P) + off
            parts.append(P); off += len(P)
    centers = np.concatenate(parts)
    pal, order = _order_by_population(centers, np.bincount(pos, weights=cnt, minlength=len(centers)))
    remap = np.zeros(len(order), np.int64); remap[order] = np.arange(len(order))
    pos = remap[pos]                                                   # → 팔레트 번호 - 1 (빈도순)
    idx = np.zeros(occ.shape, np.uint8)
    idx[m] = (pos[inv] + 1).astype(np.uint8)
    return idx, pal.astype(np.uint8)


def _nearest(colors, pal):
    """각 색에 가장 가까운 팔레트 위치(동점은 낮은 번호). 정수 연산이라 어디서 돌려도 같다. 메모리를 위해 청크 단위."""
    C = np.asarray(colors, np.int64); P = np.asarray(pal, np.int64)
    out = np.empty(len(C), np.int64)
    for s in range(0, len(C), 4096):
        out[s:s + 4096] = ((C[s:s + 4096, None, :] - P[None, :, :]) ** 2).sum(2).argmin(1)
    return out


# ───────────────────────── 내보내기 ─────────────────────────
def clean_attribution(text):
    """attribution 파일 → 공유용 출처 줄. 제목·작가·원본 URL·라이선스만 남기고 uid/face 수 같은 메타는 뺀다."""
    out = []
    for a in str(text).strip().splitlines():
        a = a.strip()
        if not a or a.lower().startswith(("uid:", "faces:", "format:")): continue
        if a not in out: out.append(a)
        if len(out) >= 3: break
    return out


def export(npz_path, k=9, view=True, name=None, attribution=None):
    """NPZ → VOXTXT 문자열. attribution 은 텍스트에 '# ' 주석으로 실리는 출처 표기(CC-BY 등)."""
    d = np.load(npz_path, allow_pickle=False)
    occ = d['occ'].astype(bool); rgb8 = d['rgb']
    meta = json.loads(str(d['meta'])) if 'meta' in d else {}
    Nx, Ny, Nz = occ.shape
    name = name or meta.get('stem') or os.path.basename(npz_path).split('_voxel')[0]
    if " " in str(name): raise ValueError(f"이름에 공백 불가: {name!r}")
    idx, pal, err, counts = quantize(occ, rgb8, k)
    L = []
    L.append(f"VOXTXT 1 {name} {Nx} {Ny} {Nz} {k}")
    L.append("PAL " + str(len(pal)) + " " + " ".join("#%02X%02X%02X" % tuple(int(c) for c in p) for p in pal))
    L.append(f"# 텍스트 복셀 {Nx}×{Ny}×{Nz} (폭x길이x높이). 0=빈칸, 1~{len(pal)}=PAL 색.")
    L.append("# Z0=바닥. 각 층은 위에서 본 모양: 줄=폭, 가로=길이(왼쪽=앞). VIEW side 는 옆모습 미리보기.")
    if attribution:
        for a in clean_attribution(attribution):
            L.append("# 출처: " + a)
    if view:
        L.append("VIEW side")
        for z in range(Nz - 1, -1, -1):
            row = []
            for y in range(Ny):
                col = idx[:, y, z][::-1]           # +x 쪽에서 봄: 가장 가까운(큰 x) 복셀 색
                nz = col[col > 0]
                row.append(CHARS[int(nz[0])] if len(nz) else CHARS[0])
            L.append("".join(row))
    for z in range(Nz):
        L.append(f"Z {z}")
        for x in range(Nx):
            L.append("".join(CHARS[v] for v in idx[x, :, z]))
    return "\n".join(L) + "\n", dict(idx=idx, pal=pal, err=err, counts=counts)


# ───────────────────────── 되읽기 ─────────────────────────
def _int(tok, ln, what):
    try: return int(tok)
    except ValueError: raise ValueError(f"{ln}줄: {what} 가 정수 아님: {tok!r}") from None


def loads(text):
    """VOXTXT 문자열 → {'idx': uint8 (Nx,Ny,Nz), 'pal': uint8 (n,3), 'name': str, 'k': 팔레트 상한 또는 None}.
       규칙(순서·개수·길이·문자)을 어기면 ValueError — 채팅에서 잘려 붙은 글도 '층 부족'으로 잡아낸다."""
    idx = pal = None; name = None; dims = None; k_req = None
    section = None            # None | 'VIEW' | 'Z'
    view_rows = 0; z_next = 0; z = -1; xrow = 0
    for ln, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()                                   # \r 과 뒤쪽 공백은 허용
        s = line.strip()
        if not s or s.startswith("#"): continue
        if " " in line:                                       # 지시어 줄 (데이터 줄에는 공백이 없다)
            parts = line.split(); kw = parts[0]
            if kw == "VOXTXT":
                if idx is not None: raise ValueError(f"{ln}줄: 헤더가 두 번 나옴")
                if len(parts) not in (6, 7) or parts[1] != "1": raise ValueError(f"{ln}줄: 헤더 형식('VOXTXT 1 이름 W L H [K]')")
                Nx, Ny, Nz = (_int(v, ln, "격자 크기") for v in parts[3:6])
                if min(Nx, Ny, Nz) < 1: raise ValueError(f"{ln}줄: 격자 크기 오류 {parts[3:6]}")
                name = parts[2]; dims = (Nx, Ny, Nz); idx = np.zeros(dims, np.uint8)
                if len(parts) == 7:
                    k_req = _int(parts[6], ln, "팔레트 상한 K")
                    if not 1 <= k_req <= MAX_COLORS: raise ValueError(f"{ln}줄: 팔레트 상한 K 는 1~{MAX_COLORS} (값 {k_req})")
            elif kw == "PAL":
                if idx is None: raise ValueError(f"{ln}줄: PAL 이 헤더보다 먼저 나옴")
                if pal is not None: raise ValueError(f"{ln}줄: PAL 이 두 번 나옴")
                if section is not None: raise ValueError(f"{ln}줄: PAL 이 데이터보다 나중에 나옴")
                n = _int(parts[1], ln, "팔레트 개수") if len(parts) > 1 else 0
                if not 1 <= n <= MAX_COLORS: raise ValueError(f"{ln}줄: 팔레트 개수는 1~{MAX_COLORS} (값 {n})")
                if len(parts) != 2 + n: raise ValueError(f"{ln}줄: PAL {n}개라 했는데 색이 {len(parts) - 2}개")
                if not all(re.fullmatch(r"#[0-9A-Fa-f]{6}", h) for h in parts[2:]): raise ValueError(f"{ln}줄: 색은 #RRGGBB")
                pal = np.array([[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in parts[2:]], np.uint8)
            elif kw == "VIEW":
                if pal is None: raise ValueError(f"{ln}줄: VIEW 는 PAL 다음에 와야 함")
                if len(parts) != 2 or parts[1] not in VIEWS: raise ValueError(f"{ln}줄: 'VIEW side' 만 지원")
                if section == "Z": raise ValueError(f"{ln}줄: VIEW 는 Z 층 앞에 와야 함")
                if section == "VIEW": raise ValueError(f"{ln}줄: VIEW 가 두 번 나옴")
                section = "VIEW"; view_rows = 0
            elif kw == "Z":
                if pal is None: raise ValueError(f"{ln}줄: Z 층보다 PAL 이 먼저여야 함")
                if len(parts) != 2: raise ValueError(f"{ln}줄: 'Z <k>'")
                k = _int(parts[1], ln, "층 번호")
                if section == "VIEW" and view_rows != dims[2]: raise ValueError(f"{ln}줄: VIEW 는 {dims[2]}줄이어야 하는데 {view_rows}줄")
                if section == "Z" and xrow != dims[0]: raise ValueError(f"{ln}줄: 층 {z} 이 {xrow}/{dims[0]}줄 — 줄이 누락되거나 더해짐")
                if k != z_next: raise ValueError(f"{ln}줄: 층 {k} — {z_next}층이 와야 함(층은 0부터 빠짐없이 순서대로)")
                z = k; z_next += 1; xrow = 0; section = "Z"
            else:
                raise ValueError(f"{ln}줄: 알 수 없는 지시어 {kw!r}")
            continue
        # ── 데이터 줄 ──
        Nx, Ny, Nz = dims if dims else (0, 0, 0)
        if section is None: raise ValueError(f"{ln}줄: 데이터가 Z 층 시작 전에 나옴")
        need = Ny
        if len(line) != need or any(c not in CHARS for c in line):
            raise ValueError(f"{ln}줄: 길이 {len(line)}(≠{need}) 또는 허용되지 않는 문자")
        vals = np.array([CHARS.index(c) for c in line], np.uint8)
        if int(vals.max()) > len(pal): raise ValueError(f"{ln}줄: 색 번호 {int(vals.max())} 이(가) 팔레트({len(pal)}개)를 넘음")
        if section == "VIEW":
            view_rows += 1
            if view_rows > Nz: raise ValueError(f"{ln}줄: VIEW 가 {Nz}줄을 넘음")
        else:
            if xrow >= Nx: raise ValueError(f"{ln}줄: 층 {z} 의 줄이 {Nx}줄을 넘음")
            idx[xrow, :, z] = vals; xrow += 1
    if idx is None or pal is None: raise ValueError("헤더(VOXTXT) 또는 PAL 이 없음")
    if section == "VIEW" and view_rows != dims[2]: raise ValueError(f"VIEW 는 {dims[2]}줄이어야 하는데 {view_rows}줄")
    if z_next != dims[2] or xrow != dims[0]:
        raise ValueError(f"층이 {z_next}/{dims[2]}개, 마지막 층 {xrow}/{dims[0]}줄 — 잘려 들어온 텍스트")
    return dict(idx=idx, pal=pal, name=name, k=k_req)


VIEWS = ("side",)


def to_npz(parsed, out_path):
    idx, pal = parsed['idx'], parsed['pal']
    occ = idx > 0
    rgb = np.zeros(idx.shape + (3,), np.uint8)
    rgb[occ] = pal[idx[occ].astype(np.int64) - 1]
    # 텍스트에는 실제 크기가 없다 → 복셀 한 칸 = 1 단위로 기록(derive.py 가 GLB 를 만들 수 있게). palette_k 는 재내보내기용.
    meta = dict(stem=parsed['name'], source="voxtxt", grid=list(idx.shape), voxel_size=1.0, palette_k=parsed['k'],
                solid_voxels=int(occ.sum()), palette=["#%02X%02X%02X" % tuple(int(c) for c in p) for p in pal])
    np.savez_compressed(out_path, occ=occ, rgb=rgb, meta=json.dumps(meta, ensure_ascii=False))
    return out_path


def write_txt(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f: f.write(text)


# ───────────────────────── CLI ─────────────────────────
def main():
    ap = argparse.ArgumentParser(description='복셀 배열 ↔ 텍스트(VOXTXT)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    e = sub.add_parser('export', help='NPZ → 텍스트'); e.add_argument('npz'); e.add_argument('--colors', type=int, default=9)
    e.add_argument('--out'); e.add_argument('--name'); e.add_argument('--no-view', action='store_true')
    i = sub.add_parser('import', help='텍스트 → NPZ'); i.add_argument('txt'); i.add_argument('--out')
    c = sub.add_parser('check', help='텍스트 규칙 검증 + 되읽기 왕복'); c.add_argument('txt')
    a = ap.parse_args()
    if a.cmd == 'export':
        stem = a.npz[:-len('_voxel.npz')] if a.npz.endswith('_voxel.npz') else a.npz
        apath = stem + '_voxel.attribution.txt'
        attr = open(apath, encoding='utf-8').read() if os.path.isfile(apath) else None
        text, info = export(a.npz, k=a.colors, view=not a.no_view, name=a.name, attribution=attr)
        out = a.out or (stem + '_voxel.txt')
        write_txt(out, text)
        rt = loads(open(out, encoding='utf-8').read())
        ok = np.array_equal(rt['idx'], info['idx']) and np.array_equal(rt['pal'], info['pal'])
        Nx, Ny, Nz = info['idx'].shape; tot = int(info['counts'].sum())
        print(f"내보냄 {out}: {Nx}×{Ny}×{Nz}, 색 {len(info['pal'])}개, {len(text):,}자 / {text.count(chr(10)):,}줄, "
              f"팔레트 평균 색차 {info['err']:.1f}/255, 되읽기 {'일치' if ok else '불일치'}")
        print("팔레트(빈도순): " + "  ".join(f"{n + 1}=" + "#%02X%02X%02X" % tuple(int(v) for v in p) + f"({100 * c / tot:.1f}%)"
                                          for n, (p, c) in enumerate(zip(info['pal'], info['counts']))))
        sys.exit(0 if ok else 1)
    elif a.cmd == 'import':
        p = loads(open(a.txt, encoding='utf-8').read())
        out = a.out or (os.path.splitext(a.txt)[0] + '_voxel.npz')
        to_npz(p, out)
        print(f"복원 {out}: {p['idx'].shape}, 색 {len(p['pal'])}개, 복셀 {int((p['idx'] > 0).sum()):,}개")
    else:
        text = open(a.txt, encoding='utf-8').read()
        p = loads(text)
        used = sorted(set(np.unique(p['idx']).tolist()) - {0})
        unused = [n for n in range(1, len(p['pal']) + 1) if n not in used]
        print(f"규칙 통과: {p['idx'].shape}, 팔레트 {len(p['pal'])}개, 사용된 색 {used}, 복셀 {int((p['idx'] > 0).sum()):,}개, {len(text):,}자"
              + (f"  (팔레트에 있지만 안 쓰인 색 {unused})" if unused else ""))


if __name__ == '__main__':
    main()
