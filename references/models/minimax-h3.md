# MiniMax H3 提示词、接口与计划格式

**本文回答**：MiniMax H3 的标签语法、输入模式边界、本地 H3 MLX 接口字段，以及 `prepare-h3-performance.py` 的计划 JSON 规范。
**什么时候读**：要把镜头卡转成 H3 请求包、核对标签或排查接口字段时。

本技能内置官方英文手册固定快照，按需查阅：[基础模式手册](../official-minimax-h3/base-en.txt)、[参考模式手册](../official-minimax-h3/ref-en.txt)、[来源与校验值](../official-minimax-h3/来源与版本.md)。具体任务与官方手册不一致时，以用户明确约定为准并如实记录差异。

## 演唱镜头的第一句

本技能的演唱请求使用参考图和一段原唱 WAV。第一句写“从输出第 0 帧（0.000 秒）立即播放原唱音频 `<Audio 1>`，从第一个采样按原速连续播放一次”。随后写本段音频内的准备、起唱、延音、接唱、收声和尾部余量。参考图负责画面，首字跟随原唱。见[首镜反例与时序核对](../04-performance-and-mouth.md#先从第-0-帧播放原声再指定表演时段)。

要沿用原唱及伴奏时，写明原声只播放一次，歌手按这段声音做口型。手册里的 `audio reuse` 描述复用原声的意图，`audio reference` 也可以只表示借用音色或节奏。提示词无法保证模型锁定时间，回片仍需贴回母版核对。

## 对白、歌词与画面文字

- 人物实际唱出或说出的原文放进 `<d>...</d>`，保留原文字词与标点；人物身份、音色、语气、动作、微表情全部写在标签外。
- **本技能约定**：`<d>` 内**不加** `[Chinese]` 等语言标记，直接写 `<d>知否，知否</d>` 或 `<d>你还会回来吗？</d>`，语言在标签外说明（官方手册要求标签内带语言标记；此处按本技能约定执行，生成后核验声音与口型）。
- `<d>` 只标记发声台词／歌词，不等于画面文字；招牌、字幕、屏幕字要另外写清。`<d>` 也不代替实际上传的 `<Audio 1>`。

## 参考标签与人物身份

- 按实际上传顺序从 1 开始编号。图片用 `<Picture N>`，唯一的原声音频用 `<Audio 1>`。只引用请求中存在的素材。
- 用 `<Subject N>` 定义贯穿镜头的人物或主体，写明其外貌取自哪些 `<Picture N>`（如 `<Subject 1>：林夏；参考素材：<Picture 1>`）；场景、服装、道具来源同样写清。
- `<Subject N>` 是提示词语义标签，不是独立锁脸字段。角色参考图要求见[场景与角色参考](../02-scene-and-character-refs.md#角色清晰的单人定妆图)。

## 输入模式

- 官方 H3 将**多模态参考模式**（`ref_images`／`ref_audios`）与**首尾帧模式**（`first_frame_image`／`last_frame_image`）设为互斥；带参考音频的演唱或对白镜头默认走 `REF2VA` 参考模式，不传首尾帧。
- 若某个本地定制部署已核实支持混合输入且任务明确需要实验，可在计划中显式设 `"allow_local_mixed_conditioning": true` 并指定 `first_frame_ref`／`last_frame_ref`（1 起始的 `references` 序号）。脚本会输出实验警告，回片须额外检查尾帧嘴形是否与尾音冲突。

## 本地 H3 MLX 接口字段

以下对应已验证的本地 **H3 MLX 服务**（非公共云 API）；服务地址从项目配置读取，不写死历史 IP，提交前核对当前已加载模型。

| 请求字段 | 内容说明 |
| --- | --- |
| `model` | 支持音频参考的 `REF2VA` 模型 ID（如 `video/MiniMax-H3-REF2VA-MLX-Serve-8bit`）；换部署时重新确认。 |
| `ref_audios` | Base64 编码的完整 PCM WAV 数组；`<Audio 1>` 对应 `ref_audios[0]`。 |
| `ref_images` | Base64 图片数组；`<Picture N>` 对应 `ref_images[N-1]`。 |
| `first_frame_image`／`last_frame_image` | 首尾帧模式的 Base64 图像；默认不与 `ref_*` 混用。 |
| `prompt` | 含标签、完整唱词／台词、片内逐字时间、连续表演区间、摄影与落幅的完整提示词（当前接口无独立逐字时间字段）。 |
| `num_frames` | 满足服务帧数步长且覆盖参考 WAV 的总帧数。 |
| `width`、`height`、`seed`、`steps`、`fast`、`stream`、`preview`、`ref_image_size` | 渲染与采样参数；完整保存实际提交值与服务响应。相同 `seed` 不保证重生成表演一致。 |

## 计划文件

以下为 `prepare-h3-performance.py` 的本地计划格式。完整 JSON Schema 见 [`assets/h3-plan.schema.json`](../../assets/h3-plan.schema.json)，可直接运行的完整示例见：
- 演唱示例：[`assets/examples/h3-singing-plan.example.json`](../../assets/examples/h3-singing-plan.example.json)
- 双人对白（含抢话叠话）示例：[`assets/examples/h3-dialogue-plan.example.json`](../../assets/examples/h3-dialogue-plan.example.json)

### 两种 Schema

- **`mv-h3-performance-plan-v1`（推荐）**：统一支持 `mode: "singing"` 与 `mode: "dialogue"`，支持单人、多人对话、叠话及听者反应。
- **`mv-h3-singing-plan-v1`（兼容旧版）**：旧版单一主唱计划（顶层 `lyrics`、`occurrence`、`singer`），保留输入字段，新生成的演唱提示词也先写原声播放指令。

### `mv-h3-performance-plan-v1` 核心字段

所有输入时间均填**母版绝对秒数**；脚本向下取起始采样、向上取结束采样，自动换算片内相对秒数，不拼接 WAV、不补静音、不变速。

| 字段 | 要求 |
| --- | --- |
| `id` | 镜号与版本（如 `E02-S05-C012-v1`）。 |
| `mode` | `"singing"` 或 `"dialogue"`。 |
| `master_sha256`、`master_start`、`master_end` | 母版 PCM WAV 哈希与连续截取窗口；若带历史 `sample_range`，脚本会校验是否过期。 |
| `language`（可选） | 在 `<d>` 标签外声明语言，如 `"中文普通话"`。 |
| `references`、`subjects`（可选） | 参考图数组（`path` 相对计划目录 + `role`）及 `<Subject N>` 到 `picture_indices`（1 起始）的绑定。 |
| `lines` | 按出现顺序排列的唱句或台词数组，每项含 `speaker`、`text`，可选 `occurrence`、`subject`（声明了 `subjects` 时必填）。 |
| `words` | 单字／词元数组：`text`、`start`、`end`、`state`（`candidate`／`verified`／`unresolved`）、`basis`；多句时每项填 1 起始的 `line`，各句拼起来忽略标点须与 `lines[line-1].text` 一致，句内字头严格递增。 |
| `performance` | 连续表演区间：`label`、`kind`、`start`、`end`、`state`（`candidate`／`verified`）、`basis`、`voice`、`mouth`、`expression`；多人时每项填 `subject`。同一 `subject` 的区间不重叠，不同 `subject` 可重叠（用于叠话和边说边听）。已定位字头必须落在所属说话人的发声区间（演唱为 `singing`／`sustain`，对白为 `speaking`）内。 |
| `scene`、`camera`、`lighting_environment`、`ending`、可选 `constraints` | 对应[镜头卡](../03-shot-card.md)的场景、摄影焦点、光线环境声、尾格落幅与附加画面要求。 |
| `request_parameters`、`render` | 接口参数与帧率规则（`fps`、`frame_base`、`frame_step`、`max_frames`，省略 `num_frames` 时自动按 `frame_base + n × frame_step` 向上取覆盖音频的最小合法帧数）。 |

`kind` 取值范围：
- `singing`：`lead_in`、`singing`、`sustain`、`breath`、`release`、`listening`
- `dialogue`：`lead_in`、`speaking`、`pause`、`breath`、`release`、`listening`

## 生成请求包与提交流程

```sh
python3 "$MV_SKILL_DIR/scripts/prepare-h3-performance.py" \
  --audio master.wav --plan shot-plan.json --output-dir shots/E02-S05/C012-v1
```

- 输出：`reference.wav`、`reference-N.*`、`plan.json`、`prompt.txt`、`request.json`、`manifest.json`。目标目录已存在会拒绝覆盖；校验失败不留半成品目录。
- `manifest.json` 状态固定为 `prepared_not_submitted`。脚本回读请求，核验正文、摘要与 WAV。若另有发送脚本，在发送处再对照最终正文和预排稿，确认播放指令仍在第一句，起唱前的动作、跨剪口的延音与尾部说明仍在，剪辑范围未被改写为表演区间。
- 提交程序发送 `request.json` 原始字节（若覆盖参数则另存真实发送字节与新 SHA-256），并把服务返回的任务 ID、进度、返回帧数、原始视频与模型声轨归档到版本目录。
