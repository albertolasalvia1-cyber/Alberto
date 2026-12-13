#!/usr/bin/env bash
# Prepara la macchina per il montaggio: trascrizione Whisper locale (modello "small" da npm).
set -e
cd "$(dirname "$0")"
pip install -q faster-whisper numpy pillow
if [ ! -f wmodel/small/model.bin ]; then
  tmp=$(mktemp -d)
  for i in 0 1 2 3; do
    (cd "$tmp" && npm pack --silent "@skillninja/shortmovie-telop-model-p$i@1.0.0" >/dev/null)
    mkdir -p "$tmp/p$i" && tar -xzf "$tmp"/skillninja-shortmovie-telop-model-p$i-1.0.0.tgz -C "$tmp/p$i"
  done
  mkdir -p wmodel/small
  cp "$tmp"/p0/package/{config.json,preprocessor_config.json,tokenizer.json,vocabulary.json} wmodel/small/
  cat "$tmp"/p0/package/model.bin.part0 "$tmp"/p1/package/model.bin.part1 \
      "$tmp"/p2/package/model.bin.part2 "$tmp"/p3/package/model.bin.part3 > wmodel/small/model.bin
  echo "$(cat "$tmp"/p0/package/model.sha256)  wmodel/small/model.bin" | sha256sum -c -
  rm -rf "$tmp"
fi
