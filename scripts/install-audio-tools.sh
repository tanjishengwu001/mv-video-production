#!/bin/sh
set -eu

script_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
audio_dir="$HOME/.local/share/mv-audio"
bin_dir="$HOME/.local/bin"
venv="$audio_dir/venv"

if [ ! -x "$venv/bin/python" ]; then
  uv venv --python 3.11 "$venv"
fi
uv pip install --python "$venv/bin/python" -r "$script_dir/requirements-audio.txt"

mkdir -p "$bin_dir"
for name in stable-ts demucs; do
  destination="$bin_dir/$name"
  if [ -L "$destination" ] && [ "$(readlink "$destination")" = "$venv/bin/$name" ]; then
    continue
  fi
  ln -s "$venv/bin/$name" "$destination"
done

runner="$audio_dir/mv-audio-python"
cat > "$runner" <<'RUNNER'
#!/bin/sh
exec "$HOME/.local/share/mv-audio/venv/bin/python" "$@"
RUNNER
chmod +x "$runner"
destination="$bin_dir/mv-audio-python"
if [ ! -L "$destination" ] || [ "$(readlink "$destination")" != "$runner" ]; then
  ln -s "$runner" "$destination"
fi
printf 'Shared audio tools: %s\nExecutable entry points: %s\n' "$venv" "$bin_dir"
