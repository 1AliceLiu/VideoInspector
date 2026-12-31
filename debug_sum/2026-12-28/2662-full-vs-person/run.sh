set -eu
umask 077
t=/tmp/opencode/helmet-abcd-bypass-20261228/deploy
b=$PWD/debug_sum/2026-12-28/2662-full-vs-person
l=$PWD/logs/2026-12-28/2662-full-vs-person
for mode in "$@"; do
 o="$l/$mode"; mkdir "$o"
 name="helmet-2662-$mode-$$"
 nvidia-smi pmon -i 2 -s um -o T > "$o/gpu.log" &
 mon=$!
 trap 'kill "$mon" 2>/dev/null || true' EXIT
 docker run --rm --name "$name" --network none --gpus device=2 -e NVIDIA_DRIVER_CAPABILITIES=all -e MODE="$mode" -v "$t:/orig:ro" -v "$PWD/server:/app/server:ro" -v "$b/replay.py:/app/test2721.py:ro" -v "$PWD/temp2/2662/Zoomed Camera (2662).mp4:/video/input.mp4:ro" -v "$o:/out" --entrypoint bash safety-detector:latest -ec '
 mkdir -p /deploy; cp -r /orig/{config.2721_video.yaml,generated,models} /deploy/
 cd /deploy
 sed -i "s/2721/2662/g;s/drop_frame_interval: 2/drop_frame_interval: 1/;s/node: b/node: a/" config.2721_video.yaml
 if [[ $MODE == full* ]]; then sed -i "/^      attach: person/d" config.2721_video.yaml; fi
 for g in generated/helmet_*/helmet/*; do
  f=$g/sgie_config.txt
  sed -i "/^maintain-aspect-ratio/a scaling-filter=1" "$f"
  if [[ $MODE == full* ]]; then sed -e "s/^process-mode=2/process-mode=1/" -e "/^operate-on-/d" -e "/^#/d" "$f" > "$g/pgie_config.txt"; f=$g/pgie_config.txt; fi
  cp "$f" "/out/$(basename "$g").ini"
 done
 sha256sum generated/helmet_*/helmet/*/*.engine > /out/engines.sha256
 cd /app
 exec python3 /app/test2721.py --config /deploy/config.2721_video.yaml --out /out --prefix "$MODE" --video-start-time "2026-12-28 15:35:42" --start-time "2026-12-28 15:35:42" --end-time "2026-12-28 15:38:35"
 ' > "$o/console.log" 2>&1 &
 job=$!
 sleep 4
 docker inspect -f '{{.State.Pid}}' "$name" > "$o/pid" || true
 wait "$job" || { tail -16 "$o/console.log"; exit 1; }
 kill "$mon" || true
 trap - EXIT
 tail -2 "$o/console.log"
done
