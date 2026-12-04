# 数据集和复现方式

发布内容按实验拆分，下载入口在 [GitHub Releases](https://github.com/zhy-hw/kv-prefix-reclaim/releases/tag/v0.2.0)。各附件的 SHA-256 见同一页面的 `SHA256SUMS.txt`。

## 从块序列重跑实验

用 Python 3.11 或 3.12 安装依赖。把所需附件解压到同一个目录，例如 `data`。

```bash
python -m pip install -r requirements.txt
python reproduce.py data/replay-128
python freeinference/replay.py data/freeinference-raw data/freeinference-events --scratch data/scratch
node pressure/verify.mjs data/pressure-128
```

三个命令分别复算首页的 128-token 主表、FreeInference 两行对照以及 78 个压力调度。FreeInference 可以用 `--weeks 2026-05-17_2026-05-23` 只跑首周，后几周需要较多内存和临时磁盘空间。各周独立冷启动。验证脚本会检查归档的请求数、写入量和命中率。

| Release 附件 | 内容 |
|---|---|
| `replay-128.zip` | Kimi、SWE-smith 两组、OpenHands 摘要两种调度、OpenHands 工具遮盖、Exgentic、三组混跑。含实验使用的完整有序块序列和已选候选块。 |
| `pressure-128.zip` | Kimi、Hermes、Pi、SWE-smith 和 OpenHands 摘要共 78 个调度的块序列、回放顺序、相对时间和标记。 |
| `freeinference-YYYY-MM-DD_YYYY-MM-DD.zip` | 16 个周包，共 119 个原始 `.jsonl.zst` 分片。全部解压到同一目录可运行全量回放。 |
| `freeinference-events.zip` | 16 份按周配对的候选事件索引。仅用于复算本项目的压缩、历史截断和工具结果改写策略。 |
| 两份 `gemini-2.5-flash_*.tar.gz` | JetBrains 的原始 OpenHands 摘要和工具遮盖归档。两个归档各含 50 次任务运行。 |

`replay-128` 的 NPZ 都是纯数字数组。每行 `rows` 依次是块偏移、完整块数、输入 token 数、候选偏移、候选数和相对毫秒。遮盖组只保留冻结后的顺序，时间列为 `-1`。压缩应用事件的输入 token 为 0，单独用于打标。数组里的整数是回放块 ID。原始作者 ID、会话名称、请求正文、工具参数和本机路径不在这些派生包里。

## 上游版本和授权

| 来源 | 固定版本和本项目使用范围 | 获取正文 |
|---|---|---|
| JetBrains OpenHands | [03f031299](https://huggingface.co/datasets/JetBrains-Research/the-complexity-trap/tree/03f031299ea00194235458d6b353242d7f5a9180/openhands)，两个 verified-50 归档 | Releases 上提供未经改动的原档，Apache-2.0。 |
| FreeInference | [bb26cf72](https://huggingface.co/datasets/harvardMadsys/freeinference_agentic_trace/tree/bb26cf72c9c20f2b05f765d88548156a74d3c253)，`release/*/traces/*.jsonl.zst` | Releases 按周提供相同的 119 个原始分片，CC BY 4.0。公开数据含有序块 ID。 |
| SWE-chat / Kimi Code | [202b071f](https://huggingface.co/datasets/SALT-NLP/SWE-chat/tree/202b071f18e03c79df5a7287565ce2ebc5ee7756)，选用 64 个会话 | 原始会话由读者在 Hugging Face 同意发布方访问条件后获取。Release 提供数值回放输入。 |
| SWE-smith | [8a379999](https://huggingface.co/datasets/liangzhidanta/claude-code-glm53-swesmith-compact-trajectories/tree/8a379999f884e18d20e1c6b550721fdc05558dcc)，使用 `full_source`、`context_correct` 和 `manifests` | 数据卡许可标为 `other`，正文从发布方下载。 |
| Exgentic AppWorld | [050c8840](https://huggingface.co/datasets/Exgentic/traces-v2/tree/050c88402f572690be4da178315203b1a15e6b61)，修补前的 `data/train/0003.parquet`，SHA-256 为 `ded6f4f2d1295aede5510db147ae3c03dd16a76e7937feb289afc1a3091795cd` | 未核实该归档的正文再发布许可，原件从发布方下载。 |
| Hermes | [HTTP 请求](https://huggingface.co/datasets/dacorvo/hf-hub-session-captures/tree/86fdbab89ace017cf82ba8a5a6c00baf818c41de)和[原生会话](https://huggingface.co/datasets/dacorvo/hf-hub-session-hermes-traces/tree/24348966ce9ae22f473d6765732a6139c34adfb5) | 原件由发布方提供。 |
| Pi | [AgentCap Transformers Coding Captures](https://huggingface.co/datasets/dacorvo/transformers-coding-session-captures) | 原件由发布方提供。 |

正文到块序列的实验使用 [GLM-5.2 tokenizer 与模板](https://huggingface.co/zai-org/GLM-5.2/tree/cf457fa734ab149ffef225f80893eb38c6ff5cdc)。Tokenizer SHA-256 为 `19e773648cb4e65de8660ea6365e10acca112d42a854923df93db4a6f333a82d`，模板 SHA-256 为 `172dc74a35e1752df75ecfb2b2cf9326d2852bb1379868ebeec9571654489679`。发布的冻结输入用于复算缓存策略，正文预处理依赖各来源自己的格式和配对规则。

## 原始数据署名

- OpenHands 轨迹来自 JetBrains Research 的 [The Complexity Trap](https://github.com/JetBrains-Research/the-complexity-trap)，作者为 Tobias Lindenbauer、Igor Slinko、Ludwig Felder、Egor Bogomolov 和 Yaroslav Zharov。归档按 [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0) 发布，Release 随附许可证。
- FreeInference 轨迹来自 Harvard MaDSys，原始分片保持不变，只在外层打包。引用 William Nixon、Muxin Tian、Yunjia Zheng、Haryadi S. Gunawi 和 Juncheng Yang 的 [From Requests to Sessions](https://doi.org/10.5281/zenodo.23903440)。许可证为 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。
