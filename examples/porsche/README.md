# 예제 — 1975 Porsche 911 (930) Turbo 복셀화

이 폴더의 파일은 원본 모델의 **2차 저작물**이라 원본과 같은 **CC-BY 4.0**을 따른다 (저장소 코드는 MIT).

- 원본: **FREE 1975 Porsche 911 (930) Turbo** by **lionsharp**
- https://sketchfab.com/3d-models/free-1975-porsche-911-930-turbo-8568d9d14a994b9cae59499f0dbed21e
- 라이선스: CC Attribution — http://creativecommons.org/licenses/by/4.0/
- 바꾼 것: 전시용 받침(`Object_140`) 제거 · 복셀화 · 길이 4.0 m로 스케일 · 색 재샘플링. 원본 `car.glb`(22 MB)는 저장소에 넣지 않았다.

## 파일

| 파일 | 내용 |
|---|---|
| `porsche_voxel.npz` | 좌표맵 아카이브 — 격자 57×128×50 · 솔리드 143,991복셀 · `color_pipeline: 2` |
| `porsche_voxel.glb` | 정점색 메시 (면 30,366 · 삼각형 60,732) |
| `porsche_voxel.vox` | MagicaVoxel (솔리드, 팔레트 255색) |
| `porsche_voxel.txt` | 텍스트 복셀 9색 · 374,800자 (파일용 — 채팅에 안 들어간다) |
| `viewer.html` | three.js 뷰어. `python3 -m http.server`로 열어야 한다 (GLB를 `file://`로 못 읽음) |
| `text/res24` · `res32` · `res40` | 채팅용 작은 버전. 각각 좌표맵·GLB·VOX·텍스트 |
| `*_voxel.attribution.txt` | 원본 출처 |

| 해상도 | 격자 | 텍스트 | 색 |
|---|---|---|---|
| `text/res24` | 11×24×10 | 3,484자 · 138줄 | 7 |
| `text/res32` | 15×32×13 | 7,379자 · 229줄 | 9 |
| `text/res40` | 18×40×16 | 12,994자 · 328줄 | 9 |

## 다시 만들기

원본 모델을 Sketchfab에서 받아 `car.glb`로 저장했다면:

```bash
V=../../scripts
$V/voxelize.sh car.glb --out . --name porsche --size-m 4.0 --text 9                         # 1단계 + 2단계, 약 25초
$V/voxelize.sh car.glb --out text/res24 --name porsche24 --size-m 4.0 --res 24 --text 7 --no-viewer
```

아카이브만 있으면 Blender 없이 1~2초:

```bash
$V/voxelize.sh --from-map porsche_voxel.npz --text 9       # GLB · VOX · 텍스트 · 뷰어 재생성
python3 $V/selfcheck.py porsche_voxel.npz                   # 셀프체크 5종
python3 $V/negative_test.py porsche_voxel.npz               # 음성 시험 8종
python3 $V/compare.py --orig car.glb --voxel porsche_voxel.glb --out compare   # README 의 비교 이미지
```

같은 입력이면 항상 같은 결과다. 좌표맵 지문(occ `1b6a81a0898a` · rgb `c118bc039c05`, md5 앞 12자)이 바뀌면 복셀화 규칙이 바뀐 것이다.
