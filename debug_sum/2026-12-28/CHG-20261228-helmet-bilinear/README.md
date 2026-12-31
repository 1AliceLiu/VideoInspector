# CHG-20261228-helmet-bilinear

2026-12-28 HKT，用户本轮明确授权即时上线 helmet 人体框双线性插值。root/Codex，具体模型与推理强度未单独提供。服务器 VideoInspector ba86855，含原工作区修改。依据 2721 对比，仅调整 split 生产 A/B 的 helmet 二级检测器。保留 person 框、1107-update 引擎和告警阈值。先 B 再 A，通过 runtime/reload.request 原子写入当前版本和请求时间重载子进程。风险为短时分析中断、告警计数重置和新插值带来的判断变化。未改业务数据。

## 变更与证据

change.diff 为本次差异。生成器限定 helmet/person，两容器同步生成器，宿主机同步共享配置，Compose 为 split 两服务增加只读挂载供后续重建，未重建镜像。原默认单实例服务不在范围内，若切换到旧镜像单实例，先重建镜像以免重新生成旧配置。before、after 和哈希文件为受限备份。独立复查已核对基线、差异和 Compose。
日志位于 logs/2026-12-28/CHG-20261228-helmet-bilinear/。events.jsonl 为事件，baseline.jsonl 和 observe.jsonl 为状态采样。运行时以当前进程新生成的 /tmp/safety-configs-* 配置、deploy/logs/server-{a,b}.log 启动记录和 runtime 状态交叉核对。Docker 标准输出未提供引擎加载明细，不能以空匹配计数判断。应用前 check.py test 对比 Compose 和生成结果，应用后 gate.py a b 核对 4 组 helmet、其他模型、服务就绪、2721、丢帧和错误。变更前 A 33/44、B 27/43，在线数随源端波动。

## 恢复

新管线无法运行、4 份配置不匹配、非目标改动、持续丢帧或在线路数持续不恢复时停止扩展。恢复前核对 after.sha256、fixed.sha256、容器 ID 和容器内脚本哈希，发现漂移先停止并确认差异。确认授权后，从 before 按原权限原子恢复三个文件和两容器脚本。若已重建且绑定只读文件，核对挂载并按新拓扑处理。逐节点按当前 revision 发新 reload.request，核验每台 4 份配置恢复及状态、帧率。禁止回放旧请求。无数据库或样本变更。拓扑、模型或构建路径变化后重新评估。
