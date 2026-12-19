from pathlib import Path
import hashlib
p = Path("gstnvinfer.cpp")
assert hashlib.sha256(p.read_bytes()).hexdigest() == "b765d43823e20ec32b7fe5a5611084e7253f22332f4749491d783d314c35f4a1"
s = p.read_text()
start = s.index("  for (guint i = 0; i < num_filled; i++) {", s.index("gst_nvinfer_process_full_frame (GstNvInfer * nvinfer, GstBuffer * inbuf,\n    NvBufSurface * in_surf)\n{"))
end = s.index("  return GST_FLOW_OK;\n}", start)
body = s[start:end]
assert body.count("i == num_filled - 1") == 1
code = r'''  // VideoInspector DS9: keep the original surfaces and frame metadata intact.
  static const bool enabled = g_strcmp0(g_getenv("VI_HELMET_GATE"), "1") == 0;
  const bool gate = enabled && nvinfer->unique_id == 3 &&
      g_strcmp0(GST_ELEMENT_NAME(nvinfer), "helmet") == 0;
  std::vector<guint> selected;
  if (gate) {
    // Per-element history, owned by this synchronous transform's streaming thread.
    using Hold = std::unordered_map<guint, gint64>;
    auto *last = static_cast<Hold *>(g_object_get_data(G_OBJECT(nvinfer), "vi-last-person"));
    if (!last) {
      last = new Hold;
      g_object_set_data_full(G_OBJECT(nvinfer), "vi-last-person", last,
          [](gpointer p) { delete static_cast<Hold *>(p); });
    }
    selected.reserve(num_filled);
    for (guint i = 0; i < num_filled; ++i) {
      auto *fm = nvds_get_nth_frame_meta(batch_meta->frame_meta_list, i);
      if (!fm || fm->batch_id != i || !fm->bInferDone) {
        selected.push_back(i);
        continue;
      }
      auto &until = (*last)[fm->source_id];
      const gint64 now = g_get_monotonic_time();
      for (auto *node = fm->obj_meta_list; node; node = node->next) {
        auto *obj = static_cast<NvDsObjectMeta *>(node->data);
        if (!obj || obj->unique_component_id == 1) {
          until = now + 500000;
          break;
        }
      }
      if (now <= until || fm->frame_num % 25 == 0)
        selected.push_back(i);
    }
    if (g_getenv("VI_GATE_TRACE"))
      g_printerr("VI_GATE %u %zu\n", num_filled, selected.size());
  }
  const guint count = gate ? selected.size() : num_filled;
  for (guint pos = 0; pos < count; ++pos) {
    const guint i = gate ? selected[pos] : pos;
'''
p.write_text("#include <unordered_map>\n" + s[:start] + code + body.split("\n",1)[1].replace("i == num_filled - 1", "pos + 1 == count") + s[end:])
