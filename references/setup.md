# 环境安装与自检

**本文回答**：怎样安装共享音频 Python 环境、需要哪些系统命令、怎样跑技能自带测试。
**什么时候读**：首次在一台机器上使用本技能，或脚本提示缺少 `mv-audio-python`、`demucs`、`stable-ts`、`ffmpeg` 时。

## 依赖概览

- **纯标准库脚本**（无需额外安装，系统有 `python3` 即可）：`convert-suno-alignment.py`、`split-lyric-audio.py`、`reconcile-lyric-timing.py`、`prepare-h3-performance.py`；`build-lyric-review.py` 与 `lyric_spectrogram.py` 另需 `PATH` 中有 `ffmpeg`／`ffprobe`。
- **共享音频环境**（供所有项目共用，安装在 `~/.local/share/mv-audio/venv`）：固定版本的 `stable-ts`、`faster-whisper`、`demucs`、`torch`、`torchaudio`、`numpy`、`scipy`、`matplotlib`。需要 `uv`、Python 3.11、`ffmpeg`（已在 Apple Silicon macOS 验证；macOS 缺命令可执行 `brew install uv ffmpeg`，其他平台先核对 PyTorch 安装源）。

## 一次安装

把 `MV_SKILL_DIR` 设成本技能目录（即 `SKILL.md` 所在目录），确保 `~/.local/bin` 在 `PATH` 中：

```sh
export MV_SKILL_DIR="/path/to/mv-video-production"
"$MV_SKILL_DIR/scripts/install-audio-tools.sh"

command -v stable-ts demucs mv-audio-python ffmpeg ffprobe
mv-audio-python -c 'import stable_whisper, faster_whisper, demucs, scipy, matplotlib; print("OK")'
```

模型权重缓存供多项目复用：
- `align-lyrics.py` 优先读取 `~/.local/share/mv-audio/models/turbo` 下的本地 CTranslate2 权重，未找到时按 `--model turbo`（或 `--model large-v3`）下载到 Hugging Face 用户缓存。
- `demucs` 首次运行会下载 `htdemucs` 权重到 Torch 用户缓存。

## 独立口型环境

在技能目录运行。需要 `uv`、FFmpeg、ffprobe，首次下载另需 curl。运行时读取技能内的模型代码、专用 Python 环境和经校验的两个权重。受检工程只需提供媒体与帧号。

```sh
"$MV_SKILL_DIR/scripts/install-lipsync-tools.sh"
"$MV_SKILL_DIR/scripts/mv-lipsync" check
```

默认安装到 `~/.local/share/mv-lipsync`，可在安装和使用时设置同一个绝对路径 `MV_LIPSYNC_HOME`。安装器以 Python 3.11 和 `scripts/requirements-lipsync.txt` 创建专用环境。SyncNet 与 S3FD 推理代码取自 [SyncNet](https://github.com/joonson/syncnet_python/tree/907c0b579c2e2d83f0eae1b2ac9e720cde4e5623)，保留 [MIT 许可](../scripts/_syncnet/LICENSE.md)。环境及权重不进入技能仓库。

离线安装可预先把 `syncnet_v2.model` 和 `sfd_face.pth` 放进该环境根目录的 `models/`，同时确保 uv 缓存备齐。安装器只下载缺失的权重。每次检测前按 [固定摘要](../scripts/lip_sync.py) 校验 SHA-256，校验失败即停，核实来源后单独更换损坏文件。正常检测和移帧均不联网。

## 运行单元测试

修改脚本、计划 Schema 或模板后，在技能根目录运行标准库测试套件：

```sh
python3 -m unittest discover -s tests -v
```

安装口型环境后，可用已知大偏移和方向相反的样本验证检测符号、局部冲突及源帧边界。

```sh
MV_TEST_LIPSYNC=1 "${MV_LIPSYNC_HOME:-$HOME/.local/share/mv-lipsync}/venv/bin/python" -m unittest discover -s tests -p test_lipsync.py -v
```
