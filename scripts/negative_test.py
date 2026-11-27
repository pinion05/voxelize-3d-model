#!/usr/bin/env python3
"""셀프체크가 진짜 거부하는지 시험한다 — 출력을 일부러 깨뜨린 복사본으로 selfcheck 가 실패(종료 코드 1)하는지 본다.

    python3 negative_test.py <name>_voxel.npz        # 원본은 건드리지 않는다. 임시 폴더에 복사본을 만들어 변형한다

규칙: ① 변형되지 않은 복사본은 통과해야 한다(대조군) ② 각 변형은 "실제로 적용됐는지"를 다시 읽어 확인한 뒤 셀프체크에 넘긴다
      — 변형 안 된 원본으로 '거부됨'을 보고 착각한 적이 있다.
변형: 아카이브 1바이트 · GLB 1바이트 · 텍스트 점유 1칸 · 텍스트 같은 줄 글자 교환 · 텍스트 중간 층 줄 삭제 ·
      VOX 팔레트 한 칸 밀림(옛 관례) · VOX 색 번호 0 · VOX 복셀 4개 색 교환
종료 코드: 0 = 대조군 통과 + 변형 8종 모두 거부 · 1 = 그 외
"""
import os, shutil, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def vox_chunks(b):
    """VOX 청크 목록 [(id, payload 시작 오프셋, 길이)]. MAIN 의 자식 청크를 찾는다."""
    assert b[:4] == b'VOX ', 'VOX 매직이 아님'
    off, out = 20, []
    while off < len(b):
        cid, n, m = struct.unpack_from('<4sII', b, off)
        off += 12
        if cid == b'MAIN':
            m = 0                                                 # MAIN 의 자식 청크는 MAIN 바로 뒤에 이어진다 (m = 자식 바이트 수)
        if n:
            out.append((cid, off, n))
        off += n + m
    return out


def mutate_vox(src, dst, fn):
    b = bytearray(open(src, 'rb').read())
    ch = dict((cid, (o, n)) for cid, o, n in vox_chunks(b))
    b = fn(b, ch[b'XYZI'][0], ch[b'RGBA'][0])
    assert bytes(b) != open(src, 'rb').read(), 'VOX 변형이 적용되지 않음'
    open(dst, 'wb').write(b)


def shift_palette(b, xyzi, rgba):
    old = bytes(b[rgba:rgba + 1024])
    for i in range(255, 0, -1):                                   # 옛 관례 c → c번 항목: 한 칸 밀기
        b[rgba + 4 * i:rgba + 4 * i + 4] = old[4 * (i - 1):4 * i]
    assert b[rgba + 4:rgba + 8] == old[0:4], '팔레트 밀림 미적용'
    return b


def zero_index(b, xyzi, rgba):
    n = struct.unpack_from('<I', b, xyzi)[0]
    assert b[xyzi + 4 + 3] != 0
    b[xyzi + 4 + 3] = 0
    assert b[xyzi + 4 + 3] == 0, '색 번호 0 미적용'
    return b


def swap4(b, xyzi, rgba):
    n = struct.unpack_from('<I', b, xyzi)[0]
    ci = [4 * i + 3 for i in range(n)]                            # 각 복셀의 색 번호 위치
    a = b[xyzi + 4 + ci[0]]
    j = next(k for k in range(1, n) if b[xyzi + 4 + ci[k]] != a)  # 다른 색을 가진 복셀 찾기
    pairs = [(0, j), (1, j + 1)]                                  # 복셀 4개
    before = [b[xyzi + 4 + ci[k]] for p in pairs for k in p]
    for p, q in pairs:
        b[xyzi + 4 + ci[p]], b[xyzi + 4 + ci[q]] = b[xyzi + 4 + ci[q]], b[xyzi + 4 + ci[p]]
    after = [b[xyzi + 4 + ci[k]] for p in pairs for k in p]
    assert before != after and len(set(before)) > 1, '색 교환 미적용'
    return b


def flip_byte(path, frac):
    d = bytearray(open(path, 'rb').read())
    i = int(len(d) * frac)
    d[i] ^= 0x5A
    assert bytes(d) != open(path, 'rb').read()
    open(path, 'wb').write(d)


def txt_lines(path):
    with open(path, encoding='utf-8') as f:
        return f.read().split('\n')


def txt_occupancy(lines):
    z = next(i for i, l in enumerate(lines) if l.startswith('Z '))
    for i in range(z + 1, len(lines)):
        if '0' in lines[i]:
            k = lines[i].index('0')
            lines[i] = lines[i][:k] + '1' + lines[i][k + 1:]      # 빈칸 → 색 1 (점유 1칸 변경)
            return lines
    raise AssertionError('바꿀 빈칸이 없음')


def txt_swap(lines):
    z = next(i for i, l in enumerate(lines) if l.startswith('Z '))
    for i in range(z + 1, len(lines)):
        for k in range(len(lines[i]) - 1):
            a, b = lines[i][k], lines[i][k + 1]
            if a != b and a != '0' and b != '0':                  # 점유는 그대로, 색만 뒤바뀜
                lines[i] = lines[i][:k] + b + a + lines[i][k + 2:]
                return lines
    raise AssertionError('바꿀 글자 쌍이 없음')


def txt_drop_line(lines):
    zs = [i for i, l in enumerate(lines) if l.startswith('Z ')]
    i = zs[len(zs) // 2] + 2                                      # 중간 층의 두 번째 줄
    del lines[i]
    return lines


def run(npz):
    r = subprocess.run([sys.executable, os.path.join(HERE, 'selfcheck.py'), npz], capture_output=True, text=True)
    bad = [l for l in r.stdout.splitlines() if '⚠' in l]
    return r.returncode, (bad[0].strip()[:150] if bad else '(⚠ 줄 없음)')


def main():
    if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
        raise SystemExit(__doc__)
    src = os.path.abspath(sys.argv[1]); base = os.path.basename(src)
    if not base.endswith('_voxel.npz'):
        raise SystemExit(f'[negative] <name>_voxel.npz 형태의 경로여야 한다: {base}')
    d0, stem = os.path.dirname(src), base[:-len('_voxel.npz')]
    sib = [f for f in os.listdir(d0) if f.startswith(stem + '_voxel') and f.endswith(('.npz', '.glb', '.vox', '.txt'))]
    if f'{stem}_voxel.vox' not in sib or f'{stem}_voxel.txt' not in sib:
        raise SystemExit(f'[negative] {stem}_voxel.vox 와 .txt 이 있어야 한다 — 먼저 `voxelize.sh --from-map {src} --text 9`')
    tmp = tempfile.mkdtemp(prefix='voxneg-')
    ok = True
    try:
        def fresh():
            t = tempfile.mkdtemp(dir=tmp)
            for f in sib: shutil.copy2(os.path.join(d0, f), t)
            return t
        def P(t, ext): return os.path.join(t, f'{stem}_voxel{ext}')

        rc, msg = run(P(fresh(), '.npz'))
        print(f'대조군(변형 없음)          exit={rc}  {"✓ 통과" if rc == 0 else "✗ 실패 — 시험 무효"}')
        ok &= rc == 0

        cases = []
        t = fresh(); flip_byte(P(t, '.npz'), 0.5); cases.append(('아카이브 1바이트', t))
        t = fresh(); flip_byte(P(t, '.glb'), 0.9); cases.append(('GLB 1바이트', t))
        for name, fn in (('텍스트 점유 1칸', txt_occupancy), ('텍스트 같은 줄 글자 교환', txt_swap), ('텍스트 중간 층 줄 삭제', txt_drop_line)):
            t = fresh(); p = P(t, '.txt'); old = open(p, encoding='utf-8').read(); new = '\n'.join(fn(txt_lines(p)))
            assert new != old, f'{name} 변형이 적용되지 않음'
            open(p, 'w', encoding='utf-8').write(new); cases.append((name, t))
        for name, fn in (('VOX 팔레트 한 칸 밀림(옛 관례)', shift_palette), ('VOX 색 번호 0', zero_index), ('VOX 복셀 4개 색 교환', swap4)):
            t = fresh(); mutate_vox(P(t, '.vox'), P(t, '.vox'), fn); cases.append((name, t))

        for name, t in cases:
            rc, msg = run(P(t, '.npz'))
            good = rc == 1
            ok &= good
            print(f'{name:28s} exit={rc}  {"✓ 거부" if good else "✗ 통과시킴!"}  {msg if good else ""}')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('결과:', '모두 거부 ✓' if ok else '실패 ✗')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
