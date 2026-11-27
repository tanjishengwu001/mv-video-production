# 音频时间轴

**本文回答**：怎样从母版得到可信的逐字（或逐句）时间，并切出送模用的参考音频。
**什么时候读**：拆歌或拆对白时；回片口型不准、需要回查某段时间时。

母版是唯一时间基准；分离人声只是辅助轨，先确认它相对母版的零点。时间轴要记录每段完整歌词或台词、字头、字尾、停顿、拖音和发声者。拆句边界保留相邻字和换气，不为切片方便截掉音节。

## 证据规则

自动工具只提供**候选**。下表是判断候选时的统一规则，本技能其他地方不再重复。

| 可以 | 不可以 |
| --- | --- |
| 两个**独立来源**的单字区间接近时取中值 | 把同模型家族、同源服务或同源音频的一致当成交叉验证 |
| 用粗略句窗口给候选分组 | 因候选落在窗口外就丢弃它；窗口不是核准的字界 |
| 用频谱谐波找元音和拖腔，用高频宽带噪声找部分辅音 | 把能量峰、低谷或频谱变化峰直接当字头，或仅凭频谱认定文字 |
| 合并词只显示来源给出的整段边缘 | 伪造合并词内部的字界 |
| 证据不足时按比例分配，并**标明是占位** | 把占位、模型分数或模型数量当准确率 |
| 新证据出现后修订候选并记录原因 | 覆盖原始结果；未经试听把估计标为已校准 |

机器听辨若被预先提供了候选时间，要标注可能的锚定影响。

**分歧排查顺序**：零时长 → 重复句错位 → 超出句窗口 → 落在持续弱人声里 → 引入第三来源、相邻已定位字和频谱 → 仍不确定就保留冲突候选、标 `unresolved`。

## 步骤

### 1. 分离人声与自动对齐

在项目目录内运行。先听原曲确定分析窗口，把窗口内实际唱到或说到的文字存成 UTF-8，每句一行。

```sh
demucs -n htdemucs --two-stems vocals -d cpu -o stems master.wav
VOCALS="stems/htdemucs/master/vocals.wav"

mv-audio-python "$MV_SKILL_DIR/scripts/align-lyrics.py" \
  "$VOCALS" lyrics.txt alignment.json --start "$PHRASE_START" --end "$PHRASE_END" --language zh

mv-audio-python "$MV_SKILL_DIR/scripts/plot-audio-review.py" \
  "$VOCALS" review.png --start "$PHRASE_START" --end "$PHRASE_END" --mark 12.40 知 --mark 12.66 否
```

- 用**整首母版**做 Demucs 分离，人声轨零点才与母版一致。若输入的是预裁切片段，时间从片段起点算，回贴时加上片段的母版起点。
- `align-lyrics.py` 输出的 JSON 时间已加回 `--start`，以输入音频零点为基准。原混音和分离人声可以各跑一次比较。
- `plot-audio-review.py` 的 `--mark 秒数 标签` 可重复，用来标出候选。对原混音和人声各出一张同窗口的图，可以排查分离时削弱的辅音，或被误当字头的鼓点。
- **对白同样适用**：`align-lyrics.py` 对普通语音也能对齐；文本以剧本定稿为准，叠话的两人分别建行。

### 2. 导入 Suno 时间戳（可选）

拿不到 Suno 对齐时跳过，照常用本地对齐。

1. 保留 Suno 原始返回。`words[].word` 是原始词元，`start_s`／`end_s` 相对 Suno 音频；`success: false`、零时长、合并词、时间倒序都不能当确定边界。
2. 核对 Suno 音频与母版是否同一版本：跨多个时段比对波形和时长。需要换算时记录"母版事件时间 − Suno 事件时间"的偏移；发现变速、重剪或局部漂移就逐段校准。无法核对零点时只当线索。
3. 用真实歌词、唱段顺序和 Suno 词元建立粗略乐句窗口 `phrases.json`，重复歌词逐次区分，不按句数机械平分。保留原词，不猜同音替字。
4. 转换并导入：

```sh
python3 "$MV_SKILL_DIR/scripts/convert-suno-alignment.py" \
  --input suno.json --plan phrases.json --output suno-candidates.json
```

不同模型的分歧单独统计，说明比较范围和阈值，不把分歧数说成错误数。

### 3. 建可交互审看页

```sh
python3 "$MV_SKILL_DIR/scripts/build-lyric-review.py" \
  --audio master.wav --vocals "$VOCALS" --primary alignment.json \
  --secondary suno-candidates.json --plan phrases.json --output lyric-review.html
```

- `--primary` 接受 `align-lyrics.py` 的 Stable-ts `segments` JSON，或含 `clips[].index/lyric/segments[].words（或 tokens）` 的 JSON；`--secondary`、`--tertiary` 同结构；`--plan` 是含 `clips[].index/lyric/start/end` 的乐句表。没有的参数省略。
- 页面在与波形、逐字候选相同的母版时间轴上显示时频谱和频谱变化曲线；切换原曲与人声时同步切换频谱，并计入人声轨零点偏移。页面内有逐字校准的操作说明。
- 给旧页面补频谱：`python3 "$MV_SKILL_DIR/scripts/lyric_spectrogram.py" --page lyric-review.html --refresh-template`（先备份，不重置时间和听审状态）。
- 页面依赖相邻素材目录，其中含原始音频，移动或分享时一起带上。文件已存在时换版本名，确需覆盖才用 `--force`。
- `assets/lyric-review.html` 是空白模板，直接打开会提示"尚未加载项目数据"，**不能当成交付物**。

### 4. 推算综合候选

```sh
python3 "$MV_SKILL_DIR/scripts/reconcile-lyric-timing.py" \
  --page lyric-review.html --vocals vocals-mono.wav --output estimates.json
python3 "$MV_SKILL_DIR/scripts/build-lyric-review.py" ... --estimates estimates.json --output lyric-review-v2.html
```

`--vocals` 可选，需为单声道 PCM WAV（可用 `ffmpeg -i "$VOCALS" -ac 1 vocals-mono.wav` 转换）。多个字只有一个合并区间时，先用前后字和合并段确定范围，再参考人声曲线和其他来源推测中间边界。更新自动候选时保留用户已调整、已听审的时间。按[证据规则](#证据规则)判断。

### 5. 逐字听审

- 先用各模型共同认可的关键字和乐句定范围，再逐字对着母版**正常速度**听；必要时慢放、循环听人声，最后回原曲正常速度确认。
- 优先检查分歧大的字和双唇音。双唇闭合可能早于发声，闭唇时刻不等于声学字头。
- **字尾**要在自动结束点之后继续听：持续谐波可能是拖音、混响或分离残留，回原曲区分。听审确认时，`end` 应覆盖该字的实际演唱尾音，后续切句才会保留它。
- 频谱参数（约 0.01 秒列宽、0.064 秒分析窗）决定了它只能提示位置，不是边界精度。
- 每字单独标"已听审"；之后再调整会退回待审。浏览器缓存只是便利，**必须导出 JSON 留档**；导入时会校验母版哈希与歌词结构。

### 6. 切出参考音频

```sh
python3 "$MV_SKILL_DIR/scripts/split-lyric-audio.py" \
  --audio master.wav --timeline verified.json --output-dir clips [--phrase 3 --phrase 4] [--pre 0.3 --post 0.6]
```

- 从同一 PCM WAV 母版按采样点切；核验母版哈希，拒绝切未听审的字，不覆盖已有目录。
- `--pre`、`--post` 按实际换气和邻句距离调整；默认缓冲只是起点，不能截断字头或拖音，也不要截成整数秒。
- 检查输出的 `时间映射.json`：采样范围、母版起止、片内逐字时间、音频哈希、邻句重叠警告。缓冲带入邻句或合唱时，调整或改成合句。
- 细字界仍待定但需要测试完整合句时，不必切句：用显式母版窗口和候选状态直接写 [H3 计划](models/minimax-h3.md#计划文件)。**不能为了通过切句脚本把自动结果批量标成已听审。**

## 边缘情况

- **首字贴近切片开头**：用不同起点、含前文的重叠音频分别识别再换算回母版。若同一字总贴着切片开头、母版时间却随裁切起点移动，这是切片边缘偏差，不算独立共识。
- **补了前置静音**：按实际补入的采样数换算片内时间，记录送模零点与审片帧的映射。识别器把字头标在已验证的静音里时，该结果不可信。补静音也不保证模型跟随原唱。
- **审片画面比参考音频长**：从同一母版连续补足到画面结束，不默认补静音。检查导出音频的起点、长度和容器时间基，避免极短尾段被舍去。

## 交接

列出尚未听审或无法可靠定位的字，保留候选与人工修订。逐字表之外，还要建表演区间表，见[表演与口型](04-performance-and-mouth.md)。时间轴准确也不代表口型同步，回片仍要按[验收流程](05-review-and-repair.md)检查。
