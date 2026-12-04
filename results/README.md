# 实验明细

[完整写入和前缀命中对照](../README.md#旧块回收实测)

- [扩展策略汇总](extended-replay.csv)
- [FreeInference 逐周结果](freeinference-by-week.csv)
- [各类上下文变化的处理量](event-breakdown.csv)
- [78 个压力调度](pressure-sweep.csv)

[OpenHands 工具遮盖](openhands.json)和 [Exgentic](exgentic.json) 的 JSON 给出三种策略的命中、写入量和淘汰统计。`pct` 是连续前缀命中 token 占全部输入 token 的比例，`writes` 是 HBM→DRAM 写入块次，`hbm_skips_needed_later` 用于事后核对被丢掉的块后来是否再被请求。

| 轨迹 | 回放配置 |
|---|---|
| SWE-chat / Kimi Code | 64 会话、3,522 次调用、2 次可定位压缩。会话在 1 分钟内启动，保留会话内间隔。 |
| SWE-smith | 169 会话组有 2,412 次调用，34 会话抽样组有 508 次调用。各组在 60 秒内启动，同一会话每秒发一条请求。 |
| OpenHands 摘要 | 同一批 34 会话、4,570 次调用。归档档按调用完成时间，10 分钟档使用合成启动调度（种子 71）。 |
| OpenHands 工具遮盖 | 单独的 50 次任务运行、8,788 次调用、8,223 次可定位遮盖，按归档完成时间回放。 |
| Exgentic AppWorld | 270 会话、6,972 次执行调用、4,424 次工具清单变化，按归档开始时间回放。 |
| FreeInference | 119 分片、1,222,199 次调用，使用原始周内调度，逐周冷启动。 |
| 三组合并 | Kimi 64＋SWE-smith 34＋OpenHands 摘要 34，共 132 会话、8,600 次调用，统一在 60 秒内启动。Kimi 保留原会话间隔，另两组同一会话每秒发一条请求。 |

Kimi、SWE-smith、OpenHands 和 Exgentic 的块长度为 128 token，使用 GLM-5.2 进行离线投影。轨迹回放结果与供应商线上缓存用量分别统计。FreeInference 使用发布方的块 ID 和块长。

## 数据来源

- JetBrains Research 的 OpenHands 实验归档。摘要和工具遮盖是独立实验组。[The Complexity Trap](https://huggingface.co/datasets/JetBrains-Research/the-complexity-trap)
- Exgentic 的 AppWorld 工具短名单实验。回放采用修补前的工具定义记录，工具定义变化后旧前缀仍可能再现。[Exgentic/traces-v2](https://huggingface.co/datasets/Exgentic/traces-v2/tree/050c88402f572690be4da178315203b1a15e6b61)
- SWE-chat 中可核对的 Kimi Code 会话。[SALT-NLP/SWE-chat](https://huggingface.co/datasets/SALT-NLP/SWE-chat)
- Claude Code GLM-5.3 SWE-smith 压缩轨迹。[SWE-smith 公开归档](https://huggingface.co/datasets/liangzhidanta/claude-code-glm53-swesmith-compact-trajectories)
- FreeInference 官方 Agent 轨迹。[FreeInference Agentic Trace](https://huggingface.co/datasets/harvardMadsys/freeinference_agentic_trace)
