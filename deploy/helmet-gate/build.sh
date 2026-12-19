set -eu
cd /opt/nvidia/deepstream/deepstream/sources/gst-plugins/gst-nvinfer
cp gstnvinfer.cpp /tmp/orig.cpp
python3 /gate/gate.py
diff -u --label a/gstnvinfer.cpp --label b/gstnvinfer.cpp /tmp/orig.cpp gstnvinfer.cpp > /gate/gate.patch || test $? = 1
make -B -j3 CUDA_VER=13.1
cp libnvdsgst_infer.so /gate/
