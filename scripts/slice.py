#!/usr/bin/env python3
"""복셀 배열(<name>_voxel.npz)의 단면을 ASCII로 출력한다. Blender 불필요 — numpy만 필요.

렌더가 이상할 때 색·조명을 고치기 전에 **먼저 이걸로 복셀 데이터를 확인**한다.
  #  서피스 복셀 (바깥으로 노출된 면이 있는 솔리드)
  o  솔리드 내부
  .  빈칸

사용:
  python3 slice.py model_voxel.npz                     # 가운데 y 단면
  python3 slice.py model_voxel.npz --axis x --index 40
  python3 slice.py model_voxel.npz --axis z --index 5 --width 200
  python3 slice.py model_voxel.npz --stats             # 통계만
축 의미: y 단면 = 차 옆에서 본 모습(가로 x, 세로 z) · x 단면 = 정면(가로 y, 세로 z) · z 단면 = 위에서 본 모습
"""
import sys, json, argparse
import numpy as np

DIRS = [(-1,0,0), (1,0,0), (0,-1,0), (0,1,0), (0,0,-1), (0,0,1)]

def nb(a, d, fill=False):
    p = np.pad(a, 1, mode='constant', constant_values=fill)
    sl = tuple(slice(1 + d[i], 1 + d[i] + a.shape[i]) for i in range(3))
    return p[sl]

def dir_label(d):
    """(-1,0,0) → 'x-' 처럼 방향 이름. 6방향 면 수를 헷갈리지 않게 표시한다."""
    i = [j for j in range(3) if d[j] != 0][0]
    return 'xyz'[i] + ('+' if d[i] > 0 else '-')

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('npz')
    ap.add_argument('--axis', choices=('x', 'y', 'z'), default='y')
    ap.add_argument('--index', type=int, default=None, help='단면 위치 (기본: 가운데)')
    ap.add_argument('--width', type=int, default=110, help='최대 가로 글자 수 (넘으면 건너뜀)')
    ap.add_argument('--stats', action='store_true', help='단면 대신 통계만')
    a = ap.parse_args()
    d = np.load(a.npz, allow_pickle=False)
    occ = d['occ'].astype(bool)
    rgb = d['rgb'] if 'rgb' in d else None
    Nx, Ny, Nz = occ.shape
    faces = {dd: int((occ & ~nb(occ, dd)).sum()) for dd in DIRS}
    exposed_any = occ & ~np.logical_and.reduce([nb(occ, dd) for dd in DIRS])
    print(f"grid {Nx}×{Ny}×{Nz}  solid {int(occ.sum()):,}  surface voxels {int(exposed_any.sum()):,}  "
          f"faces {sum(faces.values()):,} " +
          " ".join(f"{dir_label(k)}:{v:,}" for k, v in faces.items()))
    if 'meta' in d:
        try:
            m = json.loads(str(d['meta']))
            print("meta:", {k: m[k] for k in ('stem', 'voxel_size', 'removed_plate_objects') if k in m})
        except Exception:
            pass
    if a.stats:
        return
    idx = {'x': Nx // 2, 'y': Ny // 2, 'z': Nz // 2}[a.axis] if a.index is None else a.index
    if a.axis == 'x':   occ2, ex2 = occ[idx, :, :].T,  exposed_any[idx, :, :].T       # 가로 y, 세로 z
    elif a.axis == 'y': occ2, ex2 = occ[:, idx, :].T,  exposed_any[:, idx, :].T       # 가로 x, 세로 z
    else:               occ2, ex2 = occ[:, :, idx],     exposed_any[:, :, idx][::-1]  # 가로 x, 세로 y(위=큰 y)
    rows, cols = occ2.shape
    step = max(1, -(-cols // a.width))
    print(f"--- {a.axis}={idx} 단면 (위=위쪽, 가로 {cols}칸{'' if step == 1 else f', {step}칸 간격'}) ---")
    for r in range(rows):
        print("".join('#' if ex2[r, c] else 'o' if occ2[r, c] else '.' for c in range(0, cols, step)))

if __name__ == '__main__':
    main()
