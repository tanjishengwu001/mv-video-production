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

## 运行单元测试

修改脚本、计划 Schema 或模板后，在技能根目录运行标准库测试套件：

```sh
python3 -m unittest discover -s tests -v
```
