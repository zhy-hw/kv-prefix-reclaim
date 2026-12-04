# 实验明细

两份 JSON 给出同一批请求下三种策略的命中块次、写入量和淘汰统计。字段 `pct` 是连续前缀命中 token 占全部输入 token 的比例，`writes` 是 HBM→DRAM 写入块次。`hbm_skips_needed_later` 只用作事后检查。

| 轨迹与对照 | 配置 | DRAM 写入块次 | 总前缀命中率 |
|---|---|---:|---:|
| Kimi Code 压缩，纯 LRU → 腾位时优先删旧块 | 64 会话、3,522 调用、2 次可定位压缩 | 2,104,435 → 2,102,957 | 91.5954% 持平 |
| SWE-smith 压缩，纯 LRU → 腾位时优先删旧块 | 169 会话、2,412 调用，60 秒内启动、会话内每秒一次请求 | 281,980 → 280,495 | 81.6356% 持平 |
| OpenHands 摘要，纯 LRU → 腾位时优先删旧块 | 34 会话、4,570 调用，按归档完成时间回放 | 58,457 → 23,818 | 92.0437% 持平 |
| FreeInference，压缩 → 压缩＋历史截断＋工具结果改写 | 119 分片、1,222,199 调用，16-token 原生块，逐周冷启动 | 4,256,974,522 → 4,236,195,902 | 95.4420% → 95.4630% |

Kimi、SWE-smith、OpenHands 和 Exgentic 的块长度为 128 token，使用 GLM-5.2 进行离线投影。轨迹回放结果与供应商线上缓存用量分别统计。FreeInference 使用发布方的块 ID 和块长。

## 数据来源

- JetBrains Research 的 OpenHands 实验归档。摘要和工具遮盖是独立实验组。[The Complexity Trap](https://huggingface.co/datasets/JetBrains-Research/the-complexity-trap)
- Exgentic 的 AppWorld 工具短名单实验。回放采用修补前的工具定义记录，工具定义变化后旧前缀仍可能再现。[Exgentic/traces-v2](https://huggingface.co/datasets/Exgentic/traces-v2/tree/050c88402f572690be4da178315203b1a15e6b61)
- SWE-chat 中可核对的 Kimi Code 会话。[SALT-NLP/SWE-chat](https://huggingface.co/datasets/SALT-NLP/SWE-chat)
- Claude Code GLM-5.3 SWE-smith 压缩轨迹。[SWE-smith 公开归档](https://huggingface.co/datasets/liangzhidanta/claude-code-glm53-swesmith-compact-trajectories)
- FreeInference 官方 Agent 轨迹。[FreeInference Agentic Trace](https://huggingface.co/datasets/harvardMadsys/freeinference_agentic_trace)
