set -eu
D=$PWD/temp/helmet-gate-20261219
case "$1" in original|hold|empty|off) ;; *) exit 2 ;; esac
L=$PWD/logs/$(TZ=Asia/Hong_Kong date +%F)/helmet-gate/replay-${2:?run-id}
[[ "$2" =~ ^[A-Za-z0-9_-]+$ ]] || exit 2
mkdir -p "$L"
test ! -e "$L/$1.log"
P=/opt/nvidia/deepstream/deepstream-9.0/lib/gst-plugins/libnvdsgst_infer.so
IMG=$(docker inspect -f '{{.Image}}' safety-detector-a)
mode=$1
args=()
if [ "$mode" != original ]; then
  args=(-v "$D/libnvdsgst_infer.so:$P:ro" -e VI_GATE_TRACE=1)
  if [ "$mode" != off ]; then args+=(-e VI_HELMET_GATE=1); fi
fi
docker run --rm --network none --gpus device=2 --shm-size=1g -v "$PWD/deploy/helmet-gate:/gate:ro" -v "$PWD/temp/replay_2676:/replay:ro" -v "$PWD/deploy/generated:/app/deploy/generated:ro" "${args[@]}" --entrypoint timeout "$IMG" 90 python3 -B /gate/replay.py "$mode" > "$L/$mode.log" 2>&1
