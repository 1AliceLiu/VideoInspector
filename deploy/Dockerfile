# =============================================================================
# 安全帽/反光衣检测服务 — 生产镜像（DeepStream 9.0）
# =============================================================================
# 与 .devcontainer 同源镜像（nvcr.io/nvidia/deepstream:9.0-triton-multiarch），
# 保证 pyservicemaker / GStreamer 插件（nvinfer/nvosd/nvrtspoutsinkbin）一致。
#
# 设计:
#   - 镜像只装代码与依赖；部署根 /app/deploy 的 config/models/generated/logs
#     由 docker-compose 挂载注入（见 deploy/docker-compose.yml）
#   - 引擎与 GPU/TRT 版本绑定，不能预烤进镜像: entrypoint 启动时增量构建
#     （pt→onnx→engine），产物持久化到宿主机 ./generated/，重启秒级跳过
#
# 构建: cd deploy && docker compose build
# 启动: cd deploy && docker compose up -d    # 首启自动构建引擎, 日志看 docker logs
# =============================================================================

FROM nvcr.io/nvidia/deepstream:9.0-triton-multiarch

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DEBIAN_FRONTEND=noninteractive \
    SAFETY_CONFIG=/app/deploy/config.yaml

WORKDIR /app

# RTSP 输出服务依赖（开发容器曾手动安装的 4 个 apt 包，生产镜像需自带）
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3-gi \
        gir1.2-gstreamer-1.0 \
        gir1.2-gst-plugins-base-1.0 \
        gir1.2-gst-rtsp-server-1.0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN python3 -m pip install --no-cache-dir --break-system-packages \
    -r requirements.txt

# ultralytics 会连带安装 GUI 版 opencv 覆盖 cv2 同路径，headless 强制收尾
RUN python3 -m pip install --no-cache-dir --break-system-packages \
    --force-reinstall --no-deps opencv-python-headless==5.0.0.93

# 修复 nvurisrcbin 重连 watcher 两个缺陷（见 deploy/patches）：
# 1) 全局 3s 重连节流 + 同相位 1s 定时器导致部分无帧源永久饿死、永不重试；
# 2) RTSP 建链慢/瞬时 400 触发 reset 时，watch_source_async_state_change 在
#    state=NULL 分支提前移除 source_watch_id，该路不再重试直到整条管线重建。
COPY deploy/patches/nvurisrcbin-reconnect-retry.patch /tmp/
RUN cd /opt/nvidia/deepstream/deepstream-9.0/sources/gst-plugins/gst-nvurisrcbin \
 && patch -p1 < /tmp/nvurisrcbin-reconnect-retry.patch \
 && CUDA_VER="$(basename "$(readlink -f /usr/local/cuda)" | sed 's/^cuda-//')" \
 && make CUDA_VER="$CUDA_VER" -j"$(nproc)" \
 && install -m 0755 libnvdsgst_nvurisrcbin.so /opt/nvidia/deepstream/deepstream-9.0/lib/gst-plugins/libnvdsgst_nvurisrcbin.so \
 && install -m 0755 libnvdsgst_nvurisrcbin.so /usr/lib/x86_64-linux-gnu/gstreamer-1.0/deepstream/libnvdsgst_nvurisrcbin.so \
 && make clean CUDA_VER="$CUDA_VER" \
 && rm -f /tmp/nvurisrcbin-reconnect-retry.patch

COPY tools/ ./tools/
COPY server/ ./server/

COPY deploy/entrypoint.sh /app/deploy/entrypoint.sh
RUN chmod +x /app/deploy/entrypoint.sh \
 && mkdir -p /app/deploy/models /app/deploy/generated /app/deploy/logs

ENTRYPOINT ["/app/deploy/entrypoint.sh"]
