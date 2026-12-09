---
name: mv-video-production
description: 用歌曲或对白音轨加参考图制作 MV、音乐短剧和对白剧集。适用于舞台演唱、乐队合演、多人接唱、演唱与剧情交叉剪辑的分镜和调度，也适用于逐字时间轴、场景与角色参考图、镜头提示词、对白表演、口型验收修复、按帧剪辑、视频超分放大与 4K 交付。
---

# MV 与剧集视频制作

把一条定稿音轨（歌曲或对白）做成画面：先建时间轴，再逐镜生成、验收，最后按帧剪辑交付。

## 核心原则

**演唱镜头先播放原声，再指定表演时段。** 参考图提供人物与场景。提示词第一句写“从输出第 0 帧立即播放原唱音频 `<Audio 1>`，从第一个采样按原速连续播放一次”。歌手在真实字头起唱。呼吸、延音、接唱用音频片内时间，剪入剪出帧只进剪辑表。写稿和检查最终请求时看[首镜反例与正确写法](references/04-performance-and-mouth.md#先从第-0-帧播放原声再指定表演时段)。

1. **唯一时钟**：最终母版音轨 + 成片帧率。所有时间先记母版绝对秒数或帧，再换算。
2. **片内时间**：`片内时间 = 母版时间 − 参考音频的实际母版起点（+ 明确补入的前置静音）`。不要把母版绝对秒数直接写成镜头第几秒。
3. **证据分级**：`候选 → 技术检查通过 → 连续听审通过 → 用户确认`。四级分开记录，低一级不能顶替高一级；没能听审就标待审。
4. **表演跟着真实声音走**：持续发声期间嘴不收；闭口点由真实声线决定，不由自动字尾决定。
5. **原始映射优先**：回片先按原始映射原速听看；用户确认就停手，有错位证据才移帧。
6. **记录全链路**：准备、已提交、完成、失败、状态未知分开记；以实际请求字节、哈希和服务回执为准。
7. **成片挂连续母版**：母版从头播到尾，画面按源帧裁切去贴它，不截断尾音。

## 流程

**舞台演唱型 MV**　独唱、对唱、乐队轮唱或演唱穿插剧情时，先读[舞台演唱的切镜与多人调度](references/07-stage-performance.md)。先在乐句上排谁唱、谁回应、哪一拍切走和回来，再写单镜卡。只要分镜、复盘或更新定妆时，按所需范围交付，沿用现有影片。

```text
0 立项 → 1 音频时间轴 → 2 参考图 → 3 镜头卡 → 4 生成 → 5 验收修复 ─→ 6 剪辑交付
                                       ↑                      │
                                       └──── 需要重生成 ────────┘
```

| 阶段 | 做什么 | 产出 | 读 |
| --- | --- | --- | --- |
| 0 立项 | 锁定母版（歌曲或对白）、帧率、画幅、编号规则，建立角色与场景清单 | 母版文件与哈希、项目规格、资产清单 | [立项与剧集结构](references/00-project-and-series.md) |
| 1 音频时间轴 | 分离人声、自动对齐、多来源比对、逐字听审、切句 | 逐字表、审看页、切句 WAV | [音频时间轴](references/01-audio-timeline.md) |
| 2 参考图 | 每处布景三机位，每个角色一张清晰定妆图 | 场景图组、角色图 | [场景与角色参考](references/02-scene-and-character-refs.md) |
| 3 镜头卡 | 每镜写清画面任务、首格、摄影、光、表演、尾格 | 分镜表、镜头卡、表演区间表 | [镜头卡](references/03-shot-card.md)、[表演与口型](references/04-performance-and-mouth.md) |
| 4 生成 | 按模型格式准备请求、提交、保存回执 | 请求包、回执、回片 | [MiniMax H3](references/models/minimax-h3.md) |
| 5 验收修复 | 原始映射听看，按症状修，必要时重生成 | 验收记录、重试记录 | [回片验收与修复](references/05-review-and-repair.md) |
| 6 剪辑交付 | 按帧映射拼接、挂母版、导出检查、做审片页 | 剪辑表、成片、审片页 | [剪辑与交付](references/06-edit-and-delivery.md) |

**视频放大与无字版**　需要提升分辨率、比较超分方案、重排高清字幕或导出纯净画面时，读[视频放大与 4K 交付](references/08-video-upscaling.md)。

音频分析与视觉口型检测各用一套独立环境，见[环境安装](references/setup.md)。检查唱词、对白同步或移帧时，先读[逐人检测与移帧](references/05-review-and-repair.md#逐人检测与移帧)。

## 演唱与对白的差别

两种素材流程相同，差在时间轴的颗粒度和表演重点：

| | 演唱 | 对白 |
| --- | --- | --- |
| 时间轴 | 逐字，重复唱段标遍次 | 逐句起止为主；特写口型镜头再细到逐字 |
| 表演重点 | 拖腔保持、换气、收口 | 语速、停顿、重音、叠话、**听者反应** |
| 多人 | 谁唱哪一遍、轮唱换人点 | 谁说哪句、谁在听；正反打与轴线 |
| H3 计划 | `mode: "singing"` | `mode: "dialogue"`，每句标说话人 |

## 脚本速查

脚本都在 `scripts/` 下。`mv-audio-python` 指共享音频环境，`python3` 只需标准库。

| 脚本 | 用途 | 运行环境 | 说明在 |
| --- | --- | --- | --- |
| `install-audio-tools.sh` | 安装共享音频环境 | shell | [setup](references/setup.md) |
| `align-lyrics.py` | 已知歌词／台词的强制对齐候选 | `mv-audio-python` | [01](references/01-audio-timeline.md) |
| `plot-audio-review.py` | 指定窗口的波形 + 频谱静态图 | `mv-audio-python` | [01](references/01-audio-timeline.md) |
| `convert-suno-alignment.py` | Suno 逐词时间转候选 | `python3` | [01](references/01-audio-timeline.md) |
| `build-lyric-review.py` | 生成可交互逐字审看页 | `python3` + FFmpeg | [01](references/01-audio-timeline.md) |
| `reconcile-lyric-timing.py` | 多来源 + 人声包络推算综合候选 | `python3` | [01](references/01-audio-timeline.md) |
| `lyric_spectrogram.py` | 给旧审看页补频谱 | `python3` + FFmpeg | [01](references/01-audio-timeline.md) |
| `split-lyric-audio.py` | 按已听审时间轴从母版切句 | `python3` | [01](references/01-audio-timeline.md) |
| `prepare-h3-performance.py` | 准备 H3 演唱／对白请求包（不提交） | `python3` | [H3](references/models/minimax-h3.md) |
| `install-lipsync-tools.sh` | 安装视觉口型环境，校验模型 | shell | [setup](references/setup.md#独立口型环境) |
| `mv-lipsync check / scan / shift` | 按人查整段和剪入段，试移源帧并核对音轨 | 独立口型环境 | [05](references/05-review-and-repair.md#逐人检测与移帧) |
| `measure-audio-lag.py` | 参考音频与回片声轨的互相关偏移候选 | `mv-audio-python` | [05](references/05-review-and-repair.md) |

`prepare-h3-singing.py` 是同一脚本的兼容入口。新旧演唱计划共用第 0 帧播放规则。

## 术语

| 术语 | 含义 |
| --- | --- |
| 母版 | 定稿的完整音轨（歌曲混音或对白定稿轨），全片唯一时间基准 |
| 参考音频 | 从母版连续截取、送入模型的片段；记录母版起止采样 |
| 回片 | 模型返回的视频，含原始画面和模型声轨 |
| 原始映射 | 按参考音频母版起点把回片贴回母版，不加任何偏移 |
| 逐字表 | 每字（或词元）的母版起止、来源、听审状态 |
| 表演区间表 | 连续的起音、发声、保持、换气、收口、聆听区间，各写声音、嘴形、表情 |
| 首格／尾格 | 本镜切入后第一帧／剪出前最后一帧 |
| 插镜 | 盖在演唱或对白之上的非口型镜头，期间母版时钟继续走 |

## 项目约定

- `<d>…</d>` 内只写台词或歌词原文，**不加** `[Chinese]` 等语言标记，语言在标签外说明。这与 MiniMax 官方手册的写法不同，不能称作官方标准，回片需核验声音与口型。
- 遵守用户给出的尝试上限、停机要求和已确认版本；超出时交接未解决区间和原因。
- macOS 上 FFmpeg 优先用 VideoToolbox，细节见[剪辑与交付](references/06-edit-and-delivery.md#拼接与编码)。
