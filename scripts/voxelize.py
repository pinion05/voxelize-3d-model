# voxelize.py — 3D 모델 → 복셀 (Blender 4.2 헤드리스, 결정론적 3차원 배열 파이프라인)
#
# 실행(직접):  blender --background --python voxelize.py -- <model.glb> [옵션]
# 실행(권장):  scripts/voxelize.sh <model.glb> [옵션]   (Blender 탐지·자동 다운로드)
#
# 파이프라인 (무작위 요소 없음 — 같은 입력·옵션이면 항상 같은 복셀·같은 색)
#   1) 임포트 → 월드 변환을 메시에 구움 → 전시용 베이스 플레이트 자동 제거 → 조인
#   2) 복셀 단위 정규화(최장축 = res) → 표면 복셀화: 셀 중심↔표면 거리 ≤ √3/2 인 셀 = surface
#   3) closing(핀홀 봉합) + 외부 flood-fill → 솔리드 점유 배열 occ
#   4) 접촉 계산: 6방향 이웃이 비어 있는 면만 렌더 서피스로 선택 (배열 시프트, 벡터화)
#   5) 색: Base Color 노드 체인 평가 × 고정 7점 표면 샘플 × (2h+1)² 텍셀 평균 → 배열 bilateral
#   6) 좌표맵 아카이브 <name>_voxel.npz 를 가장 먼저 저장한다(실체) — 이 파일만 있으면 Blender 없이 모든 출력을 다시 만들 수 있다
#   7) 생성(scripts/derive.py, numpy 만): 아카이브 → GLB(정점색) · VOX(MagicaVoxel) · VOXTXT(텍스트, --text) · three.js 뷰어
#   8) 셀프체크: 출력을 다시 읽고 + 아카이브에서 다시 만들어 바이트 단위로 비교. 통계 JSON. PNG 렌더는 Blender 메시로.
import bpy, bmesh, math, time, sys, os, json, re, glob, shutil, argparse, itertools
import numpy as np
from mathutils import Vector, Matrix, bvhtree

# ───────────────────────── CLI ─────────────────────────
def parse_args():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    ap = argparse.ArgumentParser(prog='voxelize', description='3D 모델 → 복셀 (결정론적 배열 파이프라인)')
    ap.add_argument('input', help='입력 모델 (.glb/.gltf/.fbx/.obj/.stl/.ply)')
    ap.add_argument('--out', help='출력 폴더 (기본: 입력 파일 옆 voxel/)')
    ap.add_argument('--name', help='출력 파일명 stem (기본: 입력 파일 stem)')
    ap.add_argument('--res', type=int, default=128, help='최장축 복셀 수 (기본 128)')
    ap.add_argument('--size-m', type=float, default=None, help='최장축을 이 미터 크기로 스케일 (생략: 원본 단위 유지)')
    ap.add_argument('--keep-plate', action='store_true', help='전시용 베이스 플레이트 자동 제거 끄기')
    ap.add_argument('--drop', default=None, help='이 이름의 오브젝트를 추가로 제외 (쉼표 구분, 예: Object_93,Object_140)')
    ap.add_argument('--color', default=None, help='텍스처·재질색이 없는 면의 기본색 RRGGBB (기본 808080)')
    ap.add_argument('--tex-half', type=int, default=1, help='UV 주변 평균 텍셀 반경 (기본 1 → 3×3)')
    ap.add_argument('--sigma', type=float, default=0.02, help='bilateral 색차 임계값(linear), 0이면 스무딩 안 함 (기본 0.02)')
    ap.add_argument('--vox-shell', action='store_true', help='VOX를 겉면 복셀만으로 저장(편집용, 가벼움). 기본은 솔리드 전체')
    ap.add_argument('--no-render', action='store_true', help='PNG 렌더 생략')
    ap.add_argument('--map-only', action='store_true', help='좌표맵 아카이브(NPZ)만 저장 — 출력은 나중에 `voxelize.sh --from-map` 으로')
    ap.add_argument('--text', nargs='?', const=9, type=int, default=None, metavar='K',
                    help='텍스트 복셀(VOXTXT)도 저장 — 채팅 복붙용 3차원 배열, 0=빈칸·1~K=팔레트 색 (K 기본 9, 최대 35)')
    ap.add_argument('--text-no-view', action='store_true', help='텍스트에서 VIEW side 미리보기 줄을 뺀다')
    ap.add_argument('--no-viewer', action='store_true', help='three.js 뷰어 생략')
    return ap.parse_args(argv)

A = parse_args()
IN = os.path.abspath(A.input)
if not os.path.isfile(IN): raise SystemExit(f"입력 파일 없음: {IN}")
STEM = A.name or os.path.splitext(os.path.basename(IN))[0]
OUT = os.path.abspath(A.out) if A.out else os.path.join(os.path.dirname(IN), 'voxel')
os.makedirs(OUT, exist_ok=True)
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True                      # 스킬 폴더에 __pycache__ 를 남기지 않는다
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import selfcheck, voxtxt, derive                   # 되읽기 검증 · 색→인덱스 팔레트 · 아카이브→출력 (numpy 만 사용)
N = max(8, A.res)
TEX_HALF = max(0, A.tex_half)
SAMPLE_R = 0.3                       # 복셀당 고정 표면 샘플 반경 (중심 + 6방향 = 7점)
DEFAULT_RGB = A.color or '808080'

T0 = time.time(); TIMING = {}
def log(*a): print(f"[voxelize {time.time()-T0:6.1f}s]", *a, flush=True)
def mark(key, t): TIMING[key] = round(time.time() - t, 2); log(f"{key} 완료 ({TIMING[key]}s)")
def die(msg): raise SystemExit(f"[voxelize] 오류: {msg}")

# ───────────────────────── 공용 배열 도구 ─────────────────────────
DIRS = [(-1,0,0), (1,0,0), (0,-1,0), (0,1,0), (0,0,-1), (0,0,1)]
# 면 코너(격자점 0/1 오프셋). 바깥에서 봤을 때 CCW → 법선이 방향과 일치(아래에서 검증).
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

def dilate6(m, free=None):
    out = np.zeros_like(m)
    for d in DIRS: out |= nb(m, d, False)
    if free is not None: out &= free
    return out

def erode6(m):
    out = np.ones_like(m)
    for d in DIRS: out &= nb(m, d, True)      # 격자 밖은 채워진 것으로 취급(가장자리 침식 방지)
    return out

def exposed_faces(occ):
    """접촉 계산: 방향 d의 이웃이 비어 있는 복셀만. 반환 {d: bool 배열}"""
    return {d: occ & ~nb(occ, d, False) for d in DIRS}

def srgb2lin(c): return np.where(c <= 0.04045, c/12.92, ((c+0.055)/1.055)**2.4)
def lin2srgb(c): return np.where(c <= 0.0031308, c*12.92, 1.055*np.maximum(c, 0)**(1/2.4) - 0.055)

def ascii_slice(occ, exposed_any, axis, index, width=110):
    """단면 ASCII: # 서피스 복셀, o 솔리드 내부, . 빈칸. (Blender 불필요 버전은 scripts/slice.py)"""
    Nx, Ny, Nz = occ.shape
    if axis == 'x':  occ2, ex2 = occ[index, :, :].T,  exposed_any[index, :, :].T          # cols=iy rows=iz
    elif axis == 'y': occ2, ex2 = occ[:, index, :].T, exposed_any[:, index, :].T          # cols=ix rows=iz
    else:             occ2, ex2 = occ[:, :, index],     exposed_any[:, :, index][::-1]    # cols=ix rows=iy
    rows, cols = occ2.shape
    step = max(1, -(-cols // width))
    out = []
    for r in range(rows):
        out.append("".join('#' if ex2[r, c] else 'o' if occ2[r, c] else '.' for c in range(0, cols, step)))
    return "\n".join(out)

# ───────────────────────── 1. 임포트 ─────────────────────────
t = time.time()
ext = os.path.splitext(IN)[1].lower()
bpy.ops.wm.read_factory_settings(use_empty=True)
if ext in ('.glb', '.gltf'):   bpy.ops.import_scene.gltf(filepath=IN)
elif ext == '.fbx':            bpy.ops.import_scene.fbx(filepath=IN)
elif ext == '.obj':            bpy.ops.wm.obj_import(filepath=IN)
elif ext == '.stl':            bpy.ops.wm.stl_import(filepath=IN)
elif ext == '.ply':            bpy.ops.wm.ply_import(filepath=IN)
else: die(f"지원하지 않는 포맷 {ext} — glb/gltf/fbx/obj/stl/ply 만 가능 (다른 포맷은 Blender에서 GLB로 변환)")

mesh_objs = [o for o in bpy.context.scene.objects if o.type == 'MESH' and len(o.data.polygons) > 0]
if not mesh_objs: die("메시가 없는 파일")
total_faces = sum(len(o.data.polygons) for o in mesh_objs)
log(f"임포트: 메시 오브젝트 {len(mesh_objs)}개, 면 {total_faces:,}개")

# 월드 변환을 메시에 구움 (부모 Empty/아마추어가 있어도 정확). 부모 이름은 플레이트 판정 힌트로 보존.
for o in mesh_objs:
    if o.data.users > 1: o.data = o.data.copy()
    o.data.transform(o.matrix_world)
    o['_parent_name'] = o.parent.name if o.parent else ''
    o.parent = None
    o.matrix_world = Matrix.Identity(4)
    try: o.hide_set(False)
    except Exception: pass

# ───────────────────────── 2. 베이스 플레이트 자동 제거 ─────────────────────────
# 전시용 받침(바닥 평면): "아주 얇음 + 모델 전체 폭을 덮음 + 폴리곤 거의 없음" 인 오브젝트.
# 이름만으로 지우지 않는다 — 예: 'plate' 머티리얼은 차량 번호판일 수 있음.
PLATE_RE = re.compile(r'(plane|ground|floor|base|pedestal|display|shadow|backdrop)', re.I)
boxes = {}
gmin = np.full(3, 1e18); gmax = np.full(3, -1e18)
for o in mesh_objs:
    co = np.empty(len(o.data.vertices)*3, np.float64)
    o.data.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    mn, mx = co.min(0), co.max(0)
    boxes[o.name] = (mn, mx)
    gmin = np.minimum(gmin, mn); gmax = np.maximum(gmax, mx)
gext = np.maximum(gmax - gmin, 1e-12)
removed = []; suspects = []
DROP = {s.strip() for s in A.drop.split(',')} if A.drop else set()
for o in list(mesh_objs):
    why = None
    if o.name in DROP:
        why = '--drop'
    elif not A.keep_plate:
        mn, mx = boxes[o.name]; e = mx - mn
        frac = e / gext
        thin = e[2] <= 0.02 * gext[2] + 1e-9
        wide = min(frac[0], frac[1]) >= 0.5 and max(frac[0], frac[1]) >= 0.8
        few = len(o.data.polygons) <= 0.05 * total_faces
        hint = bool(PLATE_RE.search(o.name) or PLATE_RE.search(o.get('_parent_name', '')))
        if thin and wide and few: why = 'thin+wide'
        elif thin and few and hint and max(frac[0], frac[1]) >= 0.3: suspects.append(o.name)
    if why and len(mesh_objs) - len(removed) > 1:    # 전부 지우는 일은 없게
        removed.append((o.name, why)); mesh_objs.remove(o)
        bpy.data.objects.remove(o, do_unlink=True)
log("베이스 플레이트 제거:", [f"{n} ({w})" for n, w in removed] or "없음")
if suspects:
    log("얇고 이름이 평면류인 오브젝트(제거 안 함 — 트림일 수 있어 기하 기준만으로 지운다):", suspects,
        "→ 받침이 맞으면 --drop 으로 지정")

# ───────────────────────── 3. 조인 + 복셀 단위 정규화 ─────────────────────────
bpy.ops.object.select_all(action='DESELECT')
for o in mesh_objs:
    o.hide_select = False
    try: o.hide_set(False)
    except Exception: pass
    o.select_set(True)
bpy.context.view_layer.objects.active = mesh_objs[0]
if len(mesh_objs) > 1: bpy.ops.object.join()
src = bpy.context.view_layer.objects.active
src.name = "src"
me = src.data
log(f"조인: 오브젝트 {len(mesh_objs)}개 → 면 {len(me.polygons):,}개")

co = np.empty(len(me.vertices)*3, np.float64); me.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
mn, mx = co.min(0), co.max(0); ctr = (mn + mx) / 2
scale = N / (mx - mn).max()                      # 복셀 단위: 1 복셀 = 1
co = (co - ctr) * scale
me.vertices.foreach_set('co', co.ravel()); me.update()
mn, mx = co.min(0), co.max(0)
Nx, Ny, Nz = [int(math.ceil(s - 1e-9)) for s in (mx - mn)]
if min(Nx, Ny, Nz) < 1: die("모델이 평평함(한 축 두께 0) — 복셀화 불가")
vox_m = (A.size_m / N) if A.size_m else (1.0 / scale)   # 복셀 한 변의 실제 크기
log(f"격자 {Nx}×{Ny}×{Nz} (복셀 한 변 {vox_m:.4f})")
bm = bmesh.new(); bm.from_mesh(me)
bvh = bvhtree.BVHTree.FromBMesh(bm); bm.free()
mark("임포트·전처리", t)

# ───────────────────────── 4. 표면 복셀화 + 솔리드화 → occ ─────────────────────────
t = time.time()
SURF_D = math.sqrt(3) / 2 + 1e-6      # 셀 반대각: 표면이 지나가는 셀은 반드시 포함되는 보수적 기준
gx, gy, gz = np.meshgrid(np.arange(Nx) + 0.5 - Nx/2, np.arange(Ny) + 0.5 - Ny/2,
                         np.arange(Nz) + 0.5 - Nz/2, indexing='ij')
centers = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], axis=1)
surface = np.zeros(len(centers), bool)
for s in range(len(centers)):
    c = centers[s]
    loc, nrm, fi, dist = bvh.find_nearest(Vector((c[0], c[1], c[2])))
    if loc is not None and dist <= SURF_D: surface[s] = True
surface = surface.reshape(Nx, Ny, Nz)

seal = erode6(dilate6(surface))       # closing: 닫힘 ⊇ 원본 표면 (표면 셀은 절대 안 사라짐)
free = ~seal
bnd = np.zeros_like(seal)
bnd[0,:,:] = bnd[-1,:,:] = bnd[:,0,:] = bnd[:,-1,:] = bnd[:,:,0] = bnd[:,:,-1] = True
flood = bnd & free                    # 격자 경계의 빈 셀에서 시작
for _ in range(Nx + Ny + Nz):
    nxt = dilate6(flood, free)
    if np.array_equal(nxt, flood): break
    flood = nxt
occ = seal | (free & ~flood)          # 봉인된 표면 + 외부에서 도달 불가인 내부 = 솔리드
if not occ.any(): die("복셀이 하나도 없음 — 모델이 너무 작거나 --res가 너무 낮음")
exposed = exposed_faces(occ)
exposed_any = occ & ~np.logical_and.reduce([nb(occ, d, False) for d in DIRS])
n_faces = sum(int(exposed[d].sum()) for d in DIRS)
log(f"표면 {int(surface.sum()):,} → 솔리드 {int(occ.sum()):,} 복셀 (채움 {occ.mean()*100:.0f}%)")
log(f"렌더 서피스: 면 {n_faces:,}개 / 노출 복셀 {int(exposed_any.sum()):,}개")
mark("복셀화", t)

# ───────────────────────── 5. 렌더 헬퍼 ─────────────────────────
scene = bpy.context.scene
scene.render.engine = 'BLENDER_WORKBENCH'
scene.render.resolution_x, scene.render.resolution_y = 1600, 900
scene.render.image_settings.file_format = 'PNG'
sh = scene.display.shading
sh.light = 'STUDIO'
for prop, val in (('show_cavity', True), ('show_shadows', True), ('shadow_intensity', 0.35)):
    try: setattr(sh, prop, val)
    except Exception: pass
try: sh.background_type = 'WORLD'
except Exception: pass
w = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
scene.world = w
if w.use_nodes: w.node_tree.nodes["Background"].inputs[0].default_value = (0.05, 0.055, 0.07, 1)
else: w.color = (0.05, 0.055, 0.07)
bpy.ops.object.camera_add()
cam = bpy.context.active_object; scene.camera = cam

def mesh_bbox(obj):
    co = np.empty(len(obj.data.vertices)*3, np.float64)
    obj.data.vertices.foreach_get('co', co); co = co.reshape(-1, 3)
    return co.min(0), co.max(0)

def shoot(color_type, visible, path, az, el, dm=1.0, lens=50):
    """정확한 프레이밍: 바운딩 박스 8모서리를 카메라 공간에 투영해 잘리지 않는 최소 거리.
       (가로 폭만으로 거리를 정하면 키 크거나 가는 모델이 잘려 나온다.)"""
    if A.no_render: return
    mn2, mx2 = mesh_bbox(visible)
    ctr2 = (mn2 + mx2) / 2
    sh.color_type = color_type
    for o in bpy.data.objects: o.hide_render = (o is not visible)
    az_r, el_r = math.radians(az), math.radians(el)
    cam_dir = np.array([math.cos(el_r)*math.sin(az_r), -math.cos(el_r)*math.cos(az_r), math.sin(el_r)])
    fwd = -cam_dir
    right = np.cross(fwd, [0.0, 0.0, 1.0])
    right = np.array([1.0, 0.0, 0.0]) if np.linalg.norm(right) < 1e-9 else right / np.linalg.norm(right)
    up = np.cross(right, fwd)
    sensor = 36.0; aspect = scene.render.resolution_x / scene.render.resolution_y
    tan_h = (sensor / 2) / lens; tan_v = (sensor / aspect / 2) / lens
    margin = 1.12 * dm
    dist = 0.0
    for c in itertools.product(*[(mn2[i], mx2[i]) for i in range(3)]):
        p = np.array(c) - ctr2
        d0 = float(p @ cam_dir)
        dist = max(dist, d0 + abs(float(p @ right)) * margin / tan_h,
                        d0 + abs(float(p @ up)) * margin / tan_v)
    cam.location = Vector((ctr2 + cam_dir * dist).tolist())
    cam.data.lens = lens
    cam.rotation_euler = (Vector(ctr2.tolist()) - cam.location).to_track_quat('-Z', 'Y').to_euler()
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    log("렌더", os.path.basename(path))

shoot('TEXTURE', src, f"{OUT}/{STEM}_orig_front3q.png", 30, 10)
shoot('TEXTURE', src, f"{OUT}/{STEM}_orig_side.png", 90, 6)

# ───────────────────────── 6. 색: 노드 체인 평가기 ─────────────────────────
# glTF 임포터는 baseColorFactor × baseColorTexture 를 ShaderNodeMix(blend MULTIPLY, Factor 1, A=텍스처, B=상수)로 만든다.
# 머티리얼의 '첫 TEX_IMAGE'를 쓰면 안 된다 — ORM(러프니스/메탈릭) 텍스처일 수 있다. Base Color 체인을 따라간다.
t = time.time()
uvl = me.uv_layers.active.data if me.uv_layers.active else None
cattr = None
if len(me.color_attributes):
    cattr = me.color_attributes.active_color or me.color_attributes[0]
cache = {}
for mat in me.materials:
    if not mat or not mat.use_nodes: continue
    for n in mat.node_tree.nodes:
        if n.type == 'TEX_IMAGE' and n.image and n.image.name not in cache:
            im = n.image
            try:
                if not im.has_data: im.pixels[0]
                if im.size[0] > 512: im.scale(512, max(1, int(im.size[1]*512/im.size[0])))
                buf = np.empty(im.size[0]*im.size[1]*4, np.float32)
                im.pixels.foreach_get(buf)
                arr = buf.reshape(im.size[1], im.size[0], 4)
                cs = im.colorspace_settings.name
                if not im.is_float and cs == 'sRGB':
                    # 8비트 sRGB 이미지의 pixels 는 "표시값"(sRGB 인코딩 그대로)이다 — linear 가 아니다.
                    # 셰이더가 보는 텍셀값은 이것을 sRGB→linear 로 바꾼 것. (27장 전부 PIL 독립 디코딩과 대조해 실측)
                    # linear 로 착각하고 다시 인코딩하면 어두운 색이 최대 4배 밝아지고 채도가 빠진다. 알파는 그대로.
                    arr[..., :3] = srgb2lin(arr[..., :3])
                elif not im.is_float and cs != 'Non-Color':
                    log(f"⚠ 텍스처 {im.name}: 다루지 않는 색공간 '{cs}' — 표시값 그대로 쓴다")
                cache[im.name] = arr
            except Exception as e: log("텍스처 로드 실패:", im.name, e)

def sock_default(sock):
    try:
        v = sock.default_value
        if hasattr(v, '__len__'): return np.array(list(v)[:3], np.float32)
        return np.array([v, v, v], np.float32)
    except Exception: return None

def sample_px(arr, u, vv):
    """UV 주변 (2·TEX_HALF+1)² 텍셀 평균. RGBA 4채널(linear)."""
    h_, w_, _ = arr.shape
    px = min(w_-1, max(0, int(u*w_))); py = min(h_-1, max(0, int(vv*h_)))
    x0, x1 = max(0, px-TEX_HALF), min(w_, px+TEX_HALF+1)
    y0, y1 = max(0, py-TEX_HALF), min(h_, py+TEX_HALF+1)
    return arr[y0:y1, x0:x1].reshape(-1, 4).mean(0).astype(np.float32)

def _rgb(sock, uv, depth):
    v = eval_socket(sock, uv, depth)          # numpy 배열에 `or` 체인을 쓰지 말 것 (truth value ambiguous)
    if v is None: v = sock_default(sock)
    if v is None: v = np.zeros(3, np.float32)
    return np.clip(np.asarray(v, np.float32)[:3], 0, 1)

def _scalar(sock, uv, depth, dflt):
    v = eval_socket(sock, uv, depth)
    if v is None:
        v = sock_default(sock)
        return float(v[0]) if v is not None else dflt
    return float(np.clip(v[0], 0, 1))

EVAL_ERRORS = {'n': 0, 'first': None}
def _eval_err(msg):
    # 예외를 삼키되 흠칫하지 않는다: 횟수를 세고 첫 메시지를 로그에 남긴다.
    #   ( 과거 교훈: 여기서 조용히 None 이 되면 머티리얼 기본 흰색으로 폴백돼 '흰 차'가 된다 )
    EVAL_ERRORS['n'] += 1
    if EVAL_ERRORS['first'] is None:
        EVAL_ERRORS['first'] = msg
        log("⚠ 노드 평가(첫 번째):", msg)

def eval_socket(sock, uv, depth=0):
    """소켓부터 업스트림으로 따라가 실제 알베도 색(linear RGB)을 계산. 못 풀면 None."""
    if depth > 5 or sock is None: return None
    try:
        if sock.is_linked:
            n = sock.links[0].from_node
            if n.type == 'TEX_IMAGE':
                if n.image and n.image.name in cache and uv is not None:
                    return sample_px(cache[n.image.name], uv[0], uv[1])[:3]
                return None
            if n.type in ('MIX_RGB', 'MIX'):
                ins = n.inputs
                if n.type == 'MIX_RGB':
                    ia, ib, dfac = 1, 2, 0.5
                else:
                    ia, ib = (6, 7) if len(ins) >= 8 else (1, 2)   # ShaderNodeMix RGBA
                    dfac = 1.0
                fac = _scalar(ins[0], uv, depth+1, dfac)
                a = _rgb(ins[ia], uv, depth+1); b = _rgb(ins[ib], uv, depth+1)
                bt = getattr(n, 'blend_type', 'MIX')
                if bt == 'MULTIPLY': return a*b
                if bt == 'SCREEN': return 1-(1-a)*(1-b)
                return a*(1-fac) + b*fac
            return None
        return sock_default(sock)
    except Exception as e:
        _eval_err(f"{type(e).__name__}: {e}")
        return None

def eval_alpha(sock, uv, depth=0):
    """Alpha 소켓 값(0..1): 상수 · TEX_IMAGE 의 알파 채널 · MATH(MULTIPLY).
       glTF 임포터는 baseColorFactor.a × 텍스처 알파를 MULTIPLY 로 묶는다. 못 풀면 불투명(1.0)으로 보고 예외로 센다."""
    if sock is None or depth > 5: return 1.0
    try:
        if not sock.is_linked:
            return float(np.clip(sock.default_value, 0, 1))
        n = sock.links[0].from_node
        if n.type == 'TEX_IMAGE':
            if n.image and n.image.name in cache and uv is not None:
                return float(np.clip(sample_px(cache[n.image.name], uv[0], uv[1])[3], 0, 1))
            return 1.0
        if n.type == 'MATH' and n.operation == 'MULTIPLY':
            return float(np.clip(eval_alpha(n.inputs[0], uv, depth+1) * eval_alpha(n.inputs[1], uv, depth+1), 0, 1))
        _eval_err(f"알파 노드 {n.type}({getattr(n, 'operation', '')}) 를 못 풀어 불투명으로 봄")
    except Exception as e:
        _eval_err(f"알파 평가 {type(e).__name__}: {e}")
    return 1.0

_bc = {}; _al = {}
def _bsdf_input(mat, cache_, name):
    if mat is None: return None
    if mat.name in cache_: return cache_[mat.name]
    sock = None
    if mat.use_nodes:
        for n in mat.node_tree.nodes:
            if n.type == 'BSDF_PRINCIPLED' and name in n.inputs:
                sock = n.inputs[name]; break
    cache_[mat.name] = sock
    return sock

def basecolor_socket(mat): return _bsdf_input(mat, _bc, 'Base Color')
def alpha_socket(mat):   return _bsdf_input(mat, _al, 'Alpha')

default_lin = srgb2lin(np.array([int(DEFAULT_RGB[i:i+2], 16)/255 for i in (0, 2, 4)], np.float32))
poly_cache = {}   # 폴리곤 번호 → (알베도 linear, 알파) — 앞뒤 면과 합성하기 전 값 (같은 면 위 샘플이 많아 메모이제이션)
SOURCE = dict(texture=0, material_base=0, vertex_color=0, material_diffuse=0, default=0)

def poly_own(fi):
    """폴리곤 하나의 알베도(linear)와 알파. 출처도 함께 집계한다 — 색이 틀어질 때 바로 보이게."""
    r = poly_cache.get(fi)
    if r is not None: return r
    col, alpha, src = None, 1.0, 'default'
    if fi < len(me.polygons):
        poly = me.polygons[fi]
        mat = me.materials[poly.material_index] if poly.material_index < len(me.materials) else None
        sock = basecolor_socket(mat)
        uv = tuple(uvl[poly.loop_start].uv) if uvl is not None else None
        if sock is not None:
            if uv is not None:
                col = eval_socket(sock, uv)
                if col is not None: src = 'texture'
                alpha = eval_alpha(alpha_socket(mat), uv)
            if col is None:
                col = sock_default(sock)                      # 재질의 단색 Base Color
                if col is not None: src = 'material_base'
                alpha = eval_alpha(alpha_socket(mat), None)
        if col is None and cattr is not None:             # 정점색 전용 모델
            try:
                col = np.array(cattr.data[poly.loop_start].color[:3], np.float32)
                if cattr.data_type == 'BYTE_COLOR': col = srgb2lin(col)
                src = 'vertex_color'
            except Exception: col = None
        if col is None and mat is not None:
            col = srgb2lin(np.clip(np.array(mat.diffuse_color[:3], np.float32), 0, 1))
            src = 'material_diffuse'
    if col is None: col = default_lin
    r = (np.clip(np.asarray(col, np.float32)[:3], 0, 1), float(np.clip(alpha, 0, 1)))
    poly_cache[fi] = r; SOURCE[src] += 1
    return r

# ── 겉에서 보이는 색: 앞·뒤 면과 합성 ──
# "가장 가까운 폴리곤의 색"만 쓰면 틀리는 경우가 둘 있다.
#  (1) 겉에 덮인 반투명 껍질(도장 코트 α≈0.24, 유리)이 그 부분의 색이 되어 버린다.
#  (2) 얇은 패널은 안쪽 면이 가장 가까울 수 있다 — 겉에서 보이는 바깥 면이 아니라 그 뒤의 색이 된다 (실측: 8.9%).
# 그래서 면 위에서 바깥쪽으로 FRONT_R 안의 면들을 찾아 겉에서 보는 순서로 합성하고, 반투명이면 뒤쪽도 본다.
# 바깥 방향은 격자로 정한다: 표면 복셀은 반대각(0.87복셀) 안이면 다 포함되어 중심이 실제 표면 바깥에 있는 복셀이 늘 있다.
# 그래서 "복셀 중심 → 면" 방향을 쓰면 앞·뒤가 뒤집힌다 (실측: 판정 가능한 복셀의 76%). 표면 복셀층이 표면 밖으로
# 0.87복셀까지 두꺼워져 있으니 probe 는 1복셀보다 멀리 찔러야 빈칸이 나온다.
OPAQUE, MAX_LAYERS, EPS_RAY = 0.98, 8, 1e-4
FRONT_R = 1.5                                                             # 앞쪽 탐색 거리(복셀 단위) — 코트처럼 바로 위에 붙은 껍질만
BEHIND_R = float(np.sqrt(Nx*Nx + Ny*Ny + Nz*Nz))                          # 뒤쪽은 불투명을 만날 때까지
PROBE_D = (1.0, 1.5, 2.0, 2.5)                                            # 바깥 판정 probe 거리(복셀)
BEHIND_FREE, BEHIND_ATTEN = 0.5, 0.5                                      # 뒤쪽 면: 바깥면에서 BEHIND_FREE 복셀 안은 그대로, 더 깊으면 복셀 BEHIND_ATTEN 마다 e^-1 씩 어둡게
def behind_light(a, T):
    """뒤쪽 면에 닿는 빛이 이 면을 통과하며 줄는 비율. 코트(α 작음)는 거의 그대로, 색유리(α 큼)는 투과율 T 만큼.
       뒤로 합성할 때와 앞으로 합성할 때 같은 값이 나오게 두 경로에 같이 쓴다."""
    t = min(1.0, max(0.0, (a - 0.3) / 0.4)); t = t * t * (3 - 2 * t)        # smoothstep(0.3, 0.7, a)
    return T ** t
seen_cache = {}; N_COMPOSITE = [0]

def cell_of(q):
    """격자 좌표 q(복셀 단위, 격자 중심 원점) → 셀 색인. 격자 밖이면 None."""
    i = int(math.floor(q[0] + Nx/2)); j = int(math.floor(q[1] + Ny/2)); k = int(math.floor(q[2] + Nz/2))
    return (i, j, k) if 0 <= i < Nx and 0 <= j < Ny and 0 <= k < Nz else None

def outward(loc, nrm, p):
    """면 위 점 loc 에서 바깥쪽 방향: 법선 ±쪽 PROBE_D 지점들 중 빈칸이 많은 쪽 (격자 밖은 빈칸).
       양쪽이 같으면(깊은 내부면·고립된 얇은 판) 예전 기준인 '중심 → 면' 방향."""
    n = np.array(nrm, float); L = float(np.linalg.norm(n))
    n = n / L if L > 1e-9 else n
    def n_empty(side):
        return sum(1 for t in PROBE_D if (lambda c: c is None or not occ[c])(cell_of(np.array(loc, float) + side * t * n)))
    ep, em = n_empty(1.0), n_empty(-1.0)
    if ep > em: return n
    if em > ep: return -n
    d = np.array(loc, float) - p
    return d / np.linalg.norm(d) if np.linalg.norm(d) > 1e-3 else n

def seen(fi, loc, u, key):
    """면 fi 위 점 loc 을 바깥쪽 u 에서 볼 때 실제로 보이는 색(linear). key=복셀 좌표(앞·뒤의 면이 복셀마다 다를 수 있어 복셀별 캐시).
       뒤: 반투명이면 불투명을 만날 때까지 합성. 깊이마다 어둡게 본다 — 유리 아래 엔진룸을 겉면과 같은 밝기로 합성하면 뒷유리가 주황으로 보인다(실측).
       앞: FRONT_R 안의 면들을 겉에서 가까운 순으로 합성. 불투명한 면이 있으면 그것이 보이는 색이다."""
    c, a = poly_own(fi)
    k = (fi, key)
    if k in seen_cache: return seen_cache[k]
    uneg, upos = Vector((-u).tolist()), Vector(u.tolist())
    T, light = 1.0 - a, behind_light(a, 1.0 - a)
    P, last, opaque = a * c, c, a >= OPAQUE                         # P: 층별 빛 기여의 합 · T: 남은 투과율 · last: 마지막 층 색
    if not opaque:
        p = Vector((loc - u * EPS_RAY).tolist())                    # 뒤: 점점 안쪽으로
        for _ in range(MAX_LAYERS):
            hl, hn, hfi, hd = bvh.ray_cast(p, uneg, BEHIND_R)
            if hfi is None: break
            hc, ha = poly_own(hfi)
            hc = hc * light * math.exp(-max(0.0, float(np.linalg.norm(np.array(hl) - loc)) - BEHIND_FREE) / BEHIND_ATTEN)
            P = P + T * ha * hc; last = hc
            if ha >= OPAQUE: opaque = True; break
            T = T * (1.0 - ha)
            p = Vector((np.array(hl) - u * EPS_RAY).tolist())
    C = P if opaque else P + T * last                                # 불투명을 못 만나고 끝나면 남은 투과분은 마지막 색으로 (배경 없음)
    p = Vector((loc + u * EPS_RAY).tolist())                         # 앞: 점점 바깥쪽으로 (가까울수록 관찰자 쪽)
    for _ in range(MAX_LAYERS):
        hl, hn, hfi, hd = bvh.ray_cast(p, upos, FRONT_R)
        if hfi is None: break
        hc, ha = poly_own(hfi)
        if ha >= OPAQUE: C = hc; break                               # 앞을 가린 불투명 면 — 이것이 보이는 색
        C = ha * hc + (1 - ha) * behind_light(ha, 1 - ha) * C
        p = Vector((np.array(hl) + u * EPS_RAY).tolist())
    N_COMPOSITE[0] += 1
    seen_cache[k] = C
    return C

def surface_color(pt, key):
    """점 pt(복셀 단위)에서 가장 가까운 표면이 겉에서 보이는 색. 표면이 멀면 None."""
    loc, nrm, fi, dist = bvh.find_nearest(Vector((pt[0], pt[1], pt[2])))
    if loc is None or fi is None: return None
    c, a = poly_own(fi)
    if a >= OPAQUE:
        # 불투명이어도 바로 앞(바깥)에 다른 불투명 면이 있는지는 본다 — 얇은 패널의 안쪽 면이 최근접일 수 있다
        k = (fi, key)
        if k in seen_cache: return seen_cache[k]
    return seen(fi, np.array(loc, float), outward(loc, nrm, pt), key)

# 고정 7점 패턴: 중심 + 6방향 (무작위 지터 없음)
SAMPLE_OFFS = [(0,0,0)] + [(d[0]*SAMPLE_R, d[1]*SAMPLE_R, d[2]*SAMPLE_R) for d in DIRS]
vgrid = np.zeros((Nx, Ny, Nz, 3), np.float32)
valid = np.zeros((Nx, Ny, Nz), bool)
for ix, iy, iz in np.argwhere(exposed_any):
    key = (int(ix), int(iy), int(iz))
    base = np.array([ix-Nx/2+0.5, iy-Ny/2+0.5, iz-Nz/2+0.5], float)
    acc = np.zeros(3, np.float32); cnt = 0
    for off in SAMPLE_OFFS:
        c = surface_color(base + np.array(off, float), key)
        if c is not None: acc += c; cnt += 1
    if cnt:
        vgrid[ix, iy, iz] = acc / cnt; valid[ix, iy, iz] = True
log(f"색 샘플링: 노출 복셀 {int(valid.sum()):,}개 × 7점, 텍셀 {2*TEX_HALF+1}×{2*TEX_HALF+1} 평균")
if N_COMPOSITE[0]: log(f"앞·뒤 면 합성 {N_COMPOSITE[0]:,}건 (면×복셀) — 바깥쪽 면을 찾고, 코트·유리 같은 반투명 껍질은 알파 합성")
_tot = max(1, sum(SOURCE.values()))
log("색 출처(고유 폴리곤 기준): " + ", ".join(f"{k} {v:,}({v/_tot*100:.0f}%)" for k, v in SOURCE.items() if v))
if EVAL_ERRORS['n']:
    log(f"⚠ 노드 평가 예외 {EVAL_ERRORS['n']:,}회 — 해당 면은 재질 기본색/기본색으로 폴백됨. 색이 희게 나오면 이것부터 볼 것.")

# 배열 bilateral: 비슷한 색의 유효한 면 이웃만 평균 → 얼룩 노이즈는 지우되 인디케이터/그릴 같은 디테일은 보존
if A.sigma > 0:
    acc = vgrid.copy(); wsum = np.ones((Nx, Ny, Nz), np.float32)
    for d in DIRS:
        nc = nb(vgrid, d); nv_ = nb(valid, d, False)
        w = np.exp(-((nc - vgrid) ** 2).sum(-1) / A.sigma) * nv_
        acc += w[..., None] * nc; wsum += w
    vgrid = acc / wsum[..., None]
    log("bilateral 스무딩 1회 (6면 이웃, 색차 기준)")

# 내부 복셀 색 전파: 색 없는 솔리드 셀은 이웃 색 평균 (VOX/NPZ 용)
has = valid.copy()
for _ in range(256):
    todo = occ & ~has
    if not todo.any(): break
    s = np.zeros_like(vgrid); c = np.zeros((Nx, Ny, Nz), np.float32)
    for d in DIRS:
        nh = nb(has, d, False)
        s += nb(vgrid, d) * nh[..., None]; c += nh
    fill = todo & (c > 0)
    if not fill.any(): break
    vgrid[fill] = s[fill] / c[fill][:, None]
    has |= fill
mark("색", t)

# ───────────────────────── 7. 좌표맵 아카이브 — 실체. 가장 먼저, 한 번만 저장 ─────────────────────────
# 이 뒤가 실패하든(렌더·생성·중단) 좌표맵은 이미 디스크에 있다. GLB·VOX·텍스트를 메모리 배열에서 바로 쓰지 않고
# 아카이브를 거쳐 만든다(scripts/derive.py, numpy 만) → 어떤 출력이든 아카이브만으로 다시 만들 수 있고 결과가 같다.
# 복셀화(모델 → 좌표표맵)가 어려운 단계고, 좌표맵 → 복셀 출력은 쉬운 단계다. 아카이브가 실체다.
t = time.time()
rgb8 = (np.clip(lin2srgb(vgrid), 0, 1) * 255 + 0.5).astype(np.uint8)        # 아카이브 정밀도 = 8비트 sRGB
npz_path = f"{OUT}/{STEM}_voxel.npz"
meta = dict(map_format="voxel-map 1: occ bool + rgb uint8 sRGB + meta JSON — 모든 출력은 scripts/derive.py 가 이 파일만으로 다시 만든다",
            stem=STEM, input=IN, grid=[Nx, Ny, Nz], voxel_size=vox_m, res=N,
            solid_voxels=int(occ.sum()), surface_voxels=int(exposed_any.sum()), faces=n_faces,
            removed_plate_objects=[n for n, _ in removed],
            # 좌표맵을 결정한 옵션만 적는다 — 렌더·출력 옵션은 좌표맵과 무관하므로 아카이브 바이트를 바꾸지 않게
            params={k: A.__dict__[k] for k in ('input', 'res', 'size_m', 'keep_plate', 'drop', 'color', 'tex_half', 'sigma')},
            color_sources=SOURCE, resolver_errors=EVAL_ERRORS['n'], resolver_first_error=EVAL_ERRORS['first'],
            # 색 규칙 버전: 2 = 8비트 sRGB 텍셀 디코딩 + 겉에서 보이는 면 합성 (없으면 1 = 옛 규칙 — 색이 밝고 안쪽 면 색이 섞인다)
            color_pipeline=2, composites=N_COMPOSITE[0])
np.savez_compressed(npz_path, occ=occ, rgb=rgb8, meta=json.dumps(meta))
mark("좌표맵 아카이브", t)
log(f"좌표맵 아카이브(실체): {npz_path} — 격자 {Nx}×{Ny}×{Nz}, 솔리드 {int(occ.sum()):,}복셀")

# 출처 표기(CC-BY 등)는 아카이브의 신원 정보 — 모드와 상관없이 아카이브 옆에 둔다 (텍스트의 출처 주석에도 쓰인다)
in_dir = os.path.dirname(IN); stem_in = os.path.splitext(os.path.basename(IN))[0]
for cand in glob.glob(os.path.join(in_dir, '*attribution*.txt')):
    if stem_in in os.path.basename(cand).lower() or stem_in == STEM:
        dst = f"{OUT}/{STEM}_voxel.attribution.txt"
        if os.path.abspath(cand) != os.path.abspath(dst): shutil.copy2(cand, dst); log("attribution 복사:", os.path.basename(cand))

glb_path = vox_path = text_path = viewer_path = stats_path = None; VOXI = {}; TEXT = {}
if A.map_only:
    log(f"--map-only: 좌표맵 아카이브만 저장. 출력은 나중에 `voxelize.sh --from-map {npz_path} --text 9` 으로 (Blender 불필요)")
else:
    # 렌더용 메시: 아카이브과 같은 배열·같은 정밀도에서 만든다 (면 생성은 derive.face_arrays 하나)
    t = time.time()
    P, N, C = derive.face_arrays(occ, rgb8, vox_m)
    n_face = len(P) // 4
    faces = [(4*i, 4*i + 1, 4*i + 2, 4*i + 3) for i in range(n_face)]
    cols = np.concatenate([C, np.ones((len(P), 1), np.float32)], axis=1).ravel()   # C 는 정점(=코너) 단위 (면×4, 3) → RGBA
    mesh = bpy.data.meshes.new("voxels")
    mesh.from_pydata(P.tolist(), [], faces); mesh.update()
    attr = mesh.color_attributes.new(name="col", type='FLOAT_COLOR', domain='CORNER')
    attr.data.foreach_set('color', np.asarray(cols, np.float32))
    mesh.update()
    vox = bpy.data.objects.new("voxels", mesh)
    scene.collection.objects.link(vox)
    log(f"메시: 정점 {len(P):,} 면 {n_face:,}")
    mark("메시", t)

    shoot('VERTEX', vox, f"{OUT}/{STEM}_voxel_front3q.png", 30, 10)
    shoot('VERTEX', vox, f"{OUT}/{STEM}_voxel_side.png", 90, 6)
    shoot('VERTEX', vox, f"{OUT}/{STEM}_voxel_back3q.png", 150, 12)
    shoot('VERTEX', vox, f"{OUT}/{STEM}_voxel_top.png", 0, 65, 1.0, 45)
    shoot('VERTEX', vox, f"{OUT}/{STEM}_voxel_hero.png", 35, -8, 1.0, 40)

    # ───────────────────────── 8. 생성: 아카이브 → GLB · VOX · 텍스트 · 뷰어 (numpy 만, derive.py) ─────────────────────────
    t = time.time()
    D = derive.run(npz_path, out_dir=OUT, glb=True, vox=True, vox_shell=A.vox_shell, text=A.text,
                   text_view=not A.text_no_view, viewer=not A.no_viewer, log=log)
    glb_path, vox_path, text_path, viewer_path = D['glb'], D['vox'], D['txt'], D['viewer']
    VOXI = D['vox_info'] or {}; TEXT = D['txt_info'] or {}
    mark("생성", t)

# ───────────────────────── 9. 셀프체크: 출력을 다시 읽고, 아카이브에서 다시 만들어 바이트 단위로 비교 ─────────────────────────
# "썼다"가 아니라 "읽힌다" + "아카이브만으로 같은 글자·바이트가 나온다"를 확인한다. 실패해도 파일은 남기고 로그·통계에 표시.
t = time.time()
SELF = selfcheck.check(npz_path, log=log) if not A.map_only else {}
stats = dict(meta)                                   # 아카이브(meta)에는 좌표맵의 정체만, 실행 정보는 통계 파일에
TIM = dict(TIMING); TIM['총합'] = round(time.time() - T0, 1); stats['timing'] = TIM
stats['vox'] = VOXI or None; stats['text'] = TEXT or None
stats['vox_palette_convention'] = "MagicaVoxel 공식 규격: colorIndex c → RGBA (c-1)번 항목, 0 = 빈 복셀"
stats['selfcheck'] = {k: v for k, v in SELF.items() if not k.endswith('_detail')}
FAILED = bool(SELF) and not selfcheck.passed(SELF)
if FAILED:
    log("⚠ 셀프체크 실패 — 위 줄의 사유를 먼저 해결하고 결과물을 쓰지 말 것")
stats_path = f"{OUT}/{STEM}_voxel_stats.json"
json.dump(stats, open(stats_path, 'w'), ensure_ascii=False, indent=2)
mark("셀프체크·통계", t)
print(f"\n[voxelize] 단면(가운데 y={Ny//2}): # 서피스  o 내부  . 빈칸")
print(ascii_slice(occ, exposed_any, 'y', Ny // 2))
print("\n[voxelize] 완료:")
for p in (npz_path, glb_path, vox_path, text_path, viewer_path, stats_path):
    if p: print(f"  {p}" + ("" if os.path.exists(p) else "  (생략)"))
if FAILED: raise SystemExit("[voxelize] 종료 코드 1 — 셀프체크 실패. 좌표맵 아카이브는 저장돼 있으니 원인을 고친 뒤 "
                            "`voxelize.sh --from-map " + npz_path + "` 으로 재생성한다 (복셀화을 다시 돌릴 필요 없음)")
