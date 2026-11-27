<div align="center">

# 🧊 voxelize-3d-model

**3D 모델 → 복셀, 결정론적 3차원 배열 파이프라인 — AI 에이전트 스킬**

[![Version](https://img.shields.io/badge/version-1.0.0-blue)](https://github.com/pinion05/voxelize-3d-model/tags)
[![License: MIT](https://img.shields.io/badge/code-MIT-green.svg)](LICENSE)
[![agent skill](https://img.shields.io/badge/agent-skill-SKILL.md-8A2BE2)](SKILL.md)
[![Blender](https://img.shields.io/badge/Blender-4.2%20headless-E87D0D)](references/algorithm.md)
[![VOXTXT](https://img.shields.io/badge/text%20voxel-VOXTXT%201-3FB9AE)](references/voxtxt-format.md)

**한국어** · [English](#-english)

<img src="docs/compare_turntable.gif" alt="원본 모델(왼쪽)과 복셀(오른쪽)을 같은 카메라로 회전하며 나란히 놓은 GIF" width="100%">

</div>

> **한 줄 요약: "좌표맵이 실체다."** 모델 → 복셀은 어렵고 무거운 단계라 **한 번만** 돌려 아카이브로 굳히고,
> GLB·VOX·텍스트·뷰어는 그 아카이브에서 **1~2초 만에** 몇 번이고 다시 만든다.

## ✨ 핵심

| 기능 | 설명 |
|---|---|
| 🧊 **결정론적** | 무작위·지터 없음. 같은 입력이면 좌표맵 지문이 같다 (2회 실행 실측) |
| 🧱 **솔리드 복셀** | 표면 복셀화 → closing → 밖에서 채우지 못한 빈칸 = 내부. 6면이 다 막힌 솔리드 |
| 🎨 **겉에서 보이는 색** | 8비트 텍스처 sRGB 디코딩 + 반투명 껍질(도장 코트·유리) 알파 합성 + 안쪽 면 제외 |
| 📦 **좌표맵 아카이브** | `<name>_voxel.npz`(점유 + 색 + 메타)가 실체. 모든 출력은 이 파일만 있으면 Blender 없이 재생성 |
| 💬 **텍스트 복셀 VOXTXT** | 한 글자 = 한 복셀, `0` = 빈칸, `1~n` = 팔레트. 채팅창에 복붙해 공유 |
| ✅ **셀프체크** | 매 실행 끝에 출력을 다시 읽어 아카이브와 대조하고, 아카이브에서 재생성해 **바이트 단위**로 비교 |
| 📸 **비교 캡처** | 원본 ↔ 복셀을 같은 카메라·같은 조명으로. 이 README의 이미지도 이 도구로 만들었다 |

## 📸 다각도 비교 — 원본 ↔ 복셀

예제 모델은 Sketchfab의 **FREE 1975 Porsche 911 (930) Turbo** (lionsharp, CC-BY 4.0 · 삼각형 241,260개).
위가 원본, 아래가 복셀(`--res 128` · 격자 57×128×50 · 솔리드 143,991복셀).

**같은 카메라 · 같은 조명 · 같은 재질 파라미터**로 그렸다. 원본만 복셀과 똑같이 비금속·무광으로 맞춰서
차이는 **형태와 색**만 남는다. 원본은 복셀화 때와 같은 배율(길이 4.0 m)로 맞췄고, 전시용 받침은 양쪽에서 뺐다.

![앞 3/4 원본과 복셀](docs/compare_hero.png)

**앞 3/4 · 정면**

![앞 3/4와 정면 비교](docs/compare_front.png)

**측면 · 뒤 3/4**

![측면과 뒤 3/4 비교](docs/compare_side.png)

**뒷면 · 위에서**

![뒷면과 위에서 본 비교](docs/compare_rear.png)

숫자 검증만으로는 몰랐던 것이 이 이미지에서 바로 보였다. 처음 이 비교를 만들 때 **복션이 원본보다 훨씬 밝았다**(회색 차가 은색 차).
원인은 둘이었다 — Blender `image.pixels`가 8비트 텍스처를 표시값 그대로 돌려주는 걸 linear로 착각한 것, 그리고 α 0.24짜리
도장 코트가 몸체 색을 덮어쓴 것. 둘 다 고쳤고 몸체는 페인트 `(87,84,83)`에 코트가 얹힌 `(84,82,81)`로 나온다(이전엔 `(133,133,133)`).
자세한 원인과 측정은 [`references/algorithm.md` §4](references/algorithm.md)에 있다.

## 🧱 해상도

같은 카메라·같은 배율로 놓은 4단계. 낮은 해상도에서는 작은 부품이 사라지고, 가장자리가 복셀 크기의 절반 안팎까지
밖으로 자란다(실측: 폭 1.78 → 1.83 m, 높이 1.56 → 1.67 m).

![해상도 24·32·40·128 비교](docs/resolutions.png)

| `--res` | 격자 W×L×H | 복셀 한 변 | 솔리드 복셀 | 렌더 면 | 텍스트 글자 수 | 색 |
|---|---|---|---|---|---|---|
| 24 | 11×24×10 | 16.7 cm | 1,600 | 1,046 | 3,484 | 7 |
| 32 | 15×32×13 | 12.5 cm | 3,442 | 1,848 | 7,379 | 9 |
| 40 | 18×40×16 | 10.0 cm | 6,207 | 2,800 | 12,994 | 9 |
| **128** | **57×128×50** | **3.125 cm** | **143,991** | **30,366** | 374,800 | 9 |

차량에는 128이 적당하다. 채팅용은 24~40.

## 🖥 출력물

| 파일 | 내용 |
|---|---|
| `<name>_voxel.npz` | **좌표맵 아카이브(실체)** — `occ` 점유 · `rgb` 색 · `meta` |
| `<name>_voxel.glb` | 정점색 메시. three.js · Unity · Unreal · Blender 에서 바로 씀 |
| `<name>_voxel.vox` | MagicaVoxel (솔리드 전체) |
| `<name>_voxel.txt` | 텍스트 복셀 (`--text`) |
| `viewer.html` | three.js 뷰어 — IBL + 소프트 섀도우. 드래그 회전 · 휠 줌 |
| `*_voxel_{front3q,side,back3q,top,hero}.png` | 복셀 렌더 5장 + 원본 렌더 2장 |
| `<name>_voxel_stats.json` | 통계 · 색 출처 · 셀프체크 결과 · 소요 시간 |

<img src="docs/viewer.png" alt="three.js 뷰어로 본 복셀 포르쉐" width="760">

## 💬 텍스트 복셀 — 채팅창에 복붙하는 3차원 배열

색을 `0`(빈칸)과 `1~n`(팔레트)으로 묶은 3차원 배열을 텍스트로 쓴다. 24 해상도 포르쉐는 **3,484자 · 138줄**이라
텔레그램(4,096자)·디스코드 나이트로(4,000자) 메시지 하나에 들어간다. (디스코드 무료는 2,000자라 안 된다 — 2026-11 기준.)

```text
VOXTXT 1 porsche24 11 24 10 7
PAL 7 #504D4C #3A3837 #070807 #212020 #342822 #8E8E8E #656463
# 텍스트 복셀 11×24×10 (폭x길이x높이). 0=빈칸, 1~7=PAL 색.
# Z0=바닥. 각 층은 위에서 본 모양: 줄=폭, 가로=길이(왼쪽=앞). VIEW side 는 옆모습 미리보기.
VIEW side
000000660000000000000000
000000660000000000000000
000000660021111110000000
000000663344344411250000
000111111111111122111244
011111111111121111111112
211122211111111122211122
244424211111111224221124
224422422222222444221114
444444421111222444444552
Z 0
444444421111224444430000
444444442222444434444000
443424444443333344444350
443343333333333334333555
443333333333333333333551
433333333333333333333551
443333333333333333333421
443334333333333334433422
443442444443333344444550
444444442222444434444000
444444421111222444440000
… (나머지는 examples/porsche/text/res24/porsche24_voxel.txt)
```

- `VIEW side`는 옆모습 미리보기, `Z 0`부터 `Z 9`까지는 바닥부터 위에서 본 단면. **한 글자가 복셀 하나**다.
- 위 3줄의 `66` 기둥은 앞 펜더의 안테나, 맨 아래줄 오른쪽 끝 `55`는 뒷등이다.
- 팔레트 1번이 가장 많은 색이다. 유채색과 무채색을 나눠 묶어서, 복셀 몇 개짜리 뒷등이 회색에 묻히지 않는다.
- 받은 사람은 `voxtxt.py import`로 좌표맵을 되돌리고 GLB·VOX를 만들 수 있다. 텍스트 → 좌표맵 → 텍스트 왕복은 원본과 같다(출처 주석 제외, 실측).
- 잘려서 붙은 텍스트는 **몇 번 줄이 문제인지** 알려주고 거부한다 — 예: `90줄: 층 5 이 10/11줄 — 줄이 누락되거나 더해짐`.

규칙 전체는 [`references/voxtxt-format.md`](references/voxtxt-format.md).

## 🚀 설치 · 사용

```bash
# 필요: bash, python3 + numpy, Blender 4.2 (없으면 ~/.cache/blender/ 에 자동 다운로드 — Linux x64)
git clone https://github.com/pinion05/voxelize-3d-model ~/.agents/skills/voxelize-3d-model
V=~/.agents/skills/voxelize-3d-model/scripts

# 모델 → 좌표맵 아카이브 + GLB·VOX·렌더·뷰어 (+ 텍스트 복셀). 포르쉐 128 해상도 기준 약 25초
$V/voxelize.sh 모델.glb --out ~/out --name mymodel --size-m 4.0 --text 9

# 좌표맵 아카이브만 (제일 빠름)  |  아카이브에서 출력만 다시 (Blender 불필요, 1~2초)
$V/voxelize.sh 모델.glb --out ~/out --name mymodel --map-only
$V/voxelize.sh --from-map ~/out/mymodel_voxel.npz --text 9

# 원본 ↔ 복셀 비교 캡처 (playwright + Chrome, GIF·MP4엔 ffmpeg)
python3 $V/compare.py --orig 모델.glb --voxel ~/out/mymodel_voxel.glb --out ~/out/compare

# 숏폼·릴스용 9:16 세로 — 위 = 원본, 아래 = 복셀. 세로 턴테이블 MP4(180장 = 6초) + 각도별 세로 스틸
python3 $V/compare.py --orig 모델.glb --voxel ~/out/mymodel_voxel.glb --out ~/out/short --shots mp4,sheet --vertical --gif-frames 180
```

에이전트 스킬로 쓰면 "이 모델 복셀로 바꿔줘", "복셀 텍스트로 뽑아줘" 같은 말에 [SKILL.md](SKILL.md)가 자동으로 불린다.
입력은 GLB·GLTF·FBX·OBJ·STL·PLY. 검증한 환경은 Linux x64 · Blender 4.2.8이다 (다른 OS는 `BLENDER=/path/to/blender`로 지정).

| 옵션 | 기본 | 뜻 |
|---|---|---|
| `--res N` | 128 | 최장축 복셀 수 (256이 VOX 상한) |
| `--size-m M` | 원본 단위 | 최장축을 M 미터로 |
| `--text [K]` | | 텍스트 복셀도 만든다. K = 팔레트 상한 (기본 9, 최대 35) |
| `--keep-plate` | | 전시용 받침 자동 제거 끄기 |
| `--drop A,B` | | 이 이름의 오브젝트 추가 제외 |
| `--vox-shell` | | VOX를 겉면 복셀만으로 |
| `--map-only` | | 좌표맵 아카이브만 저장 |

나머지는 `voxelize.sh --help`.

## 🧠 어떻게 동작하나

```
 1단계 · 복셀화 (Blender)              좌표맵 아카이브 (실체)             2단계 · 생성 (numpy만)
 임포트 · 월드 변환 구움                                               GLB  (정점색 메시)
 전시용 받침 자동 제거                  mymodel_voxel.npz               VOX  (MagicaVoxel)
 표면 복셀화 (보수적)          ≈17초     occ   점유 (bool)       1~2초    VOXTXT (텍스트 복셀)
 closing + 밖→안 flood-fill   ─────▶    rgb   색 (uint8 sRGB)  ─────▶   viewer.html (three.js)
 색: 겉에서 보이는 면 합성             meta  격자·복셀 크기·출처·버전      (전부 바이트까지 재현)
```

1. **표면 복셀화** — 셀 중심에서 메시까지의 거리가 반대각의 절반(`√3/2`) 이하인 셀을 표면으로. 표면이 지나가는 셀을 절대로 놓치지 않는다.
2. **솔리드화** — 1복셀 구멍을 막고(closing), 격자 가장자리에서 물을 채워 **도달 못 한 빈칸 = 내부**를 채운다. 닫힌 입체가 아닌 패널 모델에도 성립한다.
3. **렌더 서피스 선택** — `exposed[d] = occ & ~shift(occ, d)`. 6방향 이웃이 비어 있는 복셀만 그 방향 면을 갖는다. 별도 껍질 추출이 필요 없다.
4. **색** — 고정 7점에서 가장 가까운 면을 찾고, 그 점에서 **바깥쪽으로 광선**을 쐐서 겉에서 보이는 면들을 합성한다.
   반투명이면 뒤도 본다. 얇은 판의 안쪽 면이나 투명 코트가 색을 덮지 않는다.
5. **아카이브 저장** — 색 계산이 끝나자마자 `occ·rgb·meta`를 **가장 먼저, 한 번만** 저장한다. 뒤가 죽어도 좌표맵은 남는다.
6. **생성** — 아카이브의 순수 함수다. 두 단계를 따로 돌린 결과와 한 번에 돌린 결과가 바이트 단위로 같다.

알고리즘·측정값·함정 전체: [`references/algorithm.md`](references/algorithm.md)

## ✅ 검증

| 검증 | 내용 | 결과 |
|---|---|---|
| 셀프체크 5종 | NPZ 재로드 · GLB 정점/삼각형/색 대조 · VOX 복셀별 최근접 팔레트 · TXT 칸별 · **REGEN**(아카이브에서 재생성해 바이트 비교) | 예제 4개 전부 통과, 종료 코드 0 |
| 음성 시험 8종 | 깨뜨린 복사본(아카이브 1바이트 · GLB 1바이트 · 텍스트 3종 · VOX 3종)이 거부되는지 | 8/8 거부 |
| Khronos glTF Validator 2.0.0-dev.3.10 | GLB 4개 | 오류 0 · 경고 0 |
| 독립 VOX 리더 (dn-voxel-loader 0.1.10) | 크기 · 복셀 수 · 복셀별 색 | 4개 일치, 최대 색 거리 0 |
| 결정론 | 같은 입력 2회 실행 | 좌표맵 지문 일치 |
| 원본 ↔ 복셀 비교 | 같은 카메라·조명으로 6각도 | 위 이미지 |

**MagicaVoxel 자체로 열어본 건 아니다**(만든 머신에 없음). VOX는 공식 규격과 다른 리더로만 검증했다.

## 📁 구성

```
voxelize-3d-model/
├── SKILL.md                      # 에이전트 스킬: 사용법·두 단계·크기 가이드·함정
├── references/
│   ├── algorithm.md              # 알고리즘·측정값·검증·성능
│   └── voxtxt-format.md          # 텍스트 복셀 포맷 규칙
├── scripts/
│   ├── voxelize.sh               # 진입점 (1단계 + 2단계)
│   ├── voxelize.py               # 1단계: 모델 → 좌표맵 아카이브 (Blender)
│   ├── derive.py                 # 2단계: 아카이브 → GLB · VOX · VOXTXT · 뷰어 (numpy만)
│   ├── voxtxt.py                 # VOXTXT 내보내기 · 되읽기 · 팔레트
│   ├── selfcheck.py              # 셀프체크 5종
│   ├── negative_test.py          # 음성 시험 8종
│   ├── slice.py                  # 좌표맵 단면 ASCII
│   ├── compare.py (+ 템플릿)      # 원본 ↔ 복셀 비교 캡처
│   └── viewer_template.html      # three.js 뷰어
├── examples/porsche/             # 좌표맵 아카이브 · GLB · VOX · VOXTXT · 뷰어 (CC-BY 4.0, 아래 출처)
└── docs/                         # README 이미지
```

## ⚠️ 함정 하이라이트 (전부 실제로 겪음)

- **내보내기 규칙을 고쳤으면 1단계를 다시 돌리지 않는다.** `--from-map`으로 재생성하고 REGEN 검증으로 확인한다.
- **8비트 이미지의 `image.pixels`는 표시값이지 linear가 아니다.** 27장 전부 PIL 독립 디코딩과 대조했다.
- **"가장 가까운 폴리곤"은 겉에서 보이는 면이 아닐 수 있다.** 노출 복셀의 34.5%는 최근접 면이 α 0.24 코트였다.
- **VOX 색 번호는 1부터, 팔레트 항목은 (c−1)번.** `c → c번`으로 쓰면 규격을 따르는 리더에서 색이 한 칸 밀리고 1번 색은 투명이 된다.
- **Blender는 스크립트가 예외로 죽어도 종료 코드 0.** `--python-exit-code 1` 필수.

더 많은 함정은 [SKILL.md](SKILL.md)에 있다.

## 📄 라이선스 · 출처

- **코드**: [MIT](LICENSE)
- **예제 산출물(`examples/porsche/`)과 README 이미지**: 원본 모델의 2차 저작물이라 **CC-BY 4.0**을 따른다.
  원본: **FREE 1975 Porsche 911 (930) Turbo** by **lionsharp** —
  [Sketchfab](https://sketchfab.com/3d-models/free-1975-porsche-911-930-turbo-8568d9d14a994b9cae59499f0dbed21e) ·
  [CC Attribution 4.0](http://creativecommons.org/licenses/by/4.0/).
  원본 `car.glb`는 저장소에 넣지 않았다(22MB). 받침 제거·복셀화·색 재샘플링을 했다.

---

<div align="center">

# 🧊 English

</div>

## What is this

An AI-agent skill that turns a 3D model into **voxels as a deterministic 3D array** — with a tiny archive as the
single source of truth and a text format you can paste into a chat.

> **One-liner: "the voxel map is the artifact."** Model → voxels is the hard, heavy step, so it runs **once** and is
> saved as an archive. GLB, MagicaVoxel, text and the viewer are re-derived from that archive in **1–2 seconds**, byte for byte.

## Highlights

| | |
|---|---|
| Deterministic | No randomness, no jitter. Same input → same voxel-map fingerprint (verified with repeated runs) |
| Solid voxels | Surface voxelization → closing → outside flood-fill; every voxel is closed on all 6 sides |
| Seen-from-outside color | sRGB decoding of 8-bit textures + alpha compositing of clear-coat/glass + inner faces excluded |
| Voxel-map archive | `<name>_voxel.npz` (occupancy + color + meta). Every output is a pure function of this file |
| VOXTXT | One character = one voxel, `0` = empty, `1~n` = palette. Paste it into a chat |
| Self-check | Every run re-reads its outputs, compares them with the archive, and **re-derives them byte for byte** |

## Original vs voxel

Example: **FREE 1975 Porsche 911 (930) Turbo** by lionsharp (CC-BY 4.0). Top = original, bottom = voxels
(`--res 128`, grid 57×128×50, 143,991 solid voxels). Same camera, same lighting, same material parameters —
the original is switched to the voxel's non-metallic matte material so only **shape and color** differ.

![Original vs voxel, front 3/4 and front](docs/compare_front.png)

![Original vs voxel, side and rear 3/4](docs/compare_side.png)

![Original vs voxel, rear and top](docs/compare_rear.png)

Resolution ladder (`--res` 24 · 32 · 40 · 128) — [details above](#-해상도):

![Resolution ladder](docs/resolutions.png)

## Text voxels (VOXTXT)

Colors are quantized to `0` (empty) and `1~n` (palette), one character per voxel. The 24-resolution Porsche is
**3,484 characters in 138 lines**, which fits a Telegram (4,096) or Discord Nitro (4,000) message.
Chromatic and achromatic colors are clustered separately so a handful of tail-light voxels never dissolve into grey.
Format rules: [`references/voxtxt-format.md`](references/voxtxt-format.md).

## Install

```bash
git clone https://github.com/pinion05/voxelize-3d-model ~/.agents/skills/voxelize-3d-model
V=~/.agents/skills/voxelize-3d-model/scripts
$V/voxelize.sh model.glb --out ~/out --name mymodel --size-m 4.0 --text 9      # ~25 s at 128
$V/voxelize.sh --from-map ~/out/mymodel_voxel.npz --text 9                     # re-derive, no Blender, 1–2 s
python3 $V/compare.py --orig model.glb --voxel ~/out/mymodel_voxel.glb --out ~/out/compare
python3 $V/compare.py --orig model.glb --voxel ~/out/mymodel_voxel.glb --out ~/out/short --shots mp4,sheet --vertical   # 9:16 for Shorts/Reels
```

Requires bash, Python 3 + numpy and Blender 4.2 (auto-downloaded to `~/.cache/blender/` on Linux x64).
Inputs: GLB · GLTF · FBX · OBJ · STL · PLY. The skill docs ([SKILL.md](SKILL.md), references) are written in Korean.

## How it works

1. **Surface voxelization** — a cell is surface if its center is within `√3/2` of the mesh. No surface cell is ever missed.
2. **Solidify** — closing seals pinholes; a flood-fill from the grid boundary marks the outside, and whatever it cannot reach is interior.
3. **Render surface** — `exposed[d] = occ & ~shift(occ, d)`. No separate shell extraction.
4. **Color** — sample the nearest face, then cast rays **outward** and composite what is actually seen
   (opaque faces in front win; transparent coats and glass are alpha-composited with what lies behind).
5. **Archive first** — save `occ · rgb · meta` the moment colors are done. Everything after can fail; the map survives.
6. **Derive** — GLB, VOX, VOXTXT and the viewer are functions of the archive.

## Verification

| Check | Result |
|---|---|
| Self-check ×5 (NPZ · GLB · VOX · TXT · REGEN byte comparison) | 4 examples pass, exit code 0 |
| Negative tests ×8 (corrupted copies must be rejected) | 8/8 rejected |
| Khronos glTF Validator 2.0.0-dev.3.10 | 4 GLBs: 0 errors, 0 warnings |
| Independent VOX reader (dn-voxel-loader 0.1.10) | 4 files match, max color distance 0 |
| Determinism | 2 runs → identical fingerprint |

Not verified in MagicaVoxel itself (not installed on the build machine).

## License

Code: MIT. Example data under `examples/porsche/` and the README images are derivatives of a CC-BY 4.0 model
(**FREE 1975 Porsche 911 (930) Turbo** by **lionsharp**) and are distributed under CC-BY 4.0.

---

<div align="center">
<sub>모든 수치는 실측이다 — 추측은 없다.</sub><br>
<sub>Every number here was measured. Nothing is aspirational.</sub>
</div>
