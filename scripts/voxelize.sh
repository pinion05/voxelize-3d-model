#!/usr/bin/env bash
# 3D 모델 → 복셀 한 방 실행. Blender 탐지(없으면 자동 다운로드) 후 voxelize.py 를 구동한다.
#   사용: voxelize.sh <model.glb> [--out DIR] [--res 128] [--size-m 4] [--name NAME] ...
#   Blender 우선순위: $BLENDER → ~/.cache/blender/<ver> → /tmp/<ver> → PATH → 자동 다운로드
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VER="4.2.8"; SHORT="${VER%.*}"; NAME="blender-${VER}-linux-x64"

if [ $# -eq 0 ] || [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  cat <<EOF
사용: $0 <model.glb|gltf|fbx|obj|stl|ply> [옵션]        # 1단계 복셀화(Blender) → 좌표맵 아카이브 + 2단계 생성
      $0 --from-map <name>_voxel.npz [생성 옵션]         # 2단계만: 좌표맵 아카이브에서 출력을 다시 만든다 (Blender 불필요, 약 1초)

좌표맵 아카이브 <name>_voxel.npz 가 실체다. GLB·VOX·텍스트·뷰어는 전부 아카이브에서 다시 만들 수 있다.
내보내기 규칙을 바꿨으면 1단계를 다시 돌리지 말고 --from-map 으로 재생성한다.

복셀화 옵션: [--out DIR] [--name NAME] [--res 128] [--size-m M] [--keep-plate] [--drop A,B] [--color RRGGBB]
            [--tex-half 1] [--sigma 0.02] [--map-only] [--no-render] [--no-viewer]
생성 옵션:   [--text [K]] [--text-no-view] [--vox-shell] [--no-glb] [--no-vox] [--no-viewer] [--out DIR]
종료 코드: 0 = 성공 · 1 = 오류 또는 셀프체크 실패 (⚠ 줄을 볼 것)
EOF
  exit 0
fi

# 2단계만 실행: 아카이브 → 출력. Blender 가 필요 없어 Blender 탐지·다운로드 앞에서 처리한다.
if [ "${1:-}" = "--from-map" ]; then
  shift
  exec python3 "$HERE/derive.py" "$@"
fi

BIN=""
for c in "${BLENDER:-}" "$HOME/.cache/blender/$NAME/blender" "/tmp/$NAME/blender" "$(command -v blender 2>/dev/null || true)"; do
  if [ -n "$c" ] && [ -x "$c" ]; then BIN="$c"; break; fi
done

if [ -z "$BIN" ]; then
  echo "[voxelize] Blender 없음 → ~/.cache/blender/$NAME 에 다운로드" >&2
  mkdir -p "$HOME/.cache/blender"
  URL="https://mirrors.ocf.berkeley.edu/blender/release/Blender${SHORT}/${NAME}.tar.xz"
  if command -v curl >/dev/null 2>&1; then curl -fsSL "$URL" -o "$HOME/.cache/blender/blender.tar.xz"
  else wget -q "$URL" -O "$HOME/.cache/blender/blender.tar.xz"; fi
  tar -xf "$HOME/.cache/blender/blender.tar.xz" -C "$HOME/.cache/blender"
  rm -f "$HOME/.cache/blender/blender.tar.xz"
  BIN="$HOME/.cache/blender/$NAME/blender"
fi

# glTF 임포터의 INFO 로그와 렌더 진행줄은 걷어내고 [voxelize ...] 줄만 남긴다.
# --python-exit-code 1: 스크립트가 예외로 죽어도 종료 코드 1 (Blender 기본값은 0 이라 실패가 성공처럼 보인다 — 4.2.8 실측)
"$BIN" --background --python-exit-code 1 --python "$HERE/voxelize.py" -- "$@" 2>&1 | grep -vE '^[0-9:]{8} \| INFO:|^Fra:|^Blender [0-9]|^Read prefs|^$'
