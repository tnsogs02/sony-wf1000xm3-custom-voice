"""Quantitative audio QA audit for custom Sony WF-1000XM3 voice prompts."""
import glob
import math
import os
import re
import struct
import subprocess
import sys
import wave
import imageio_ffmpeg

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from repack_wf1kxm3_vp import IMAGE_SIZE, transcode_to_mp3, unpack_official_bin


def analyze_audio(path: str, ff: str):
    if path.lower().endswith(".wav"):
        with wave.open(path, "rb") as w:
            ch, sw, sr, nf = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(nf)
        dur = nf / sr
        if sw == 2:
            samples = struct.unpack(f"<{nf * ch}h", raw)
            if ch > 1:
                samples = [sum(samples[i : i + ch]) / ch for i in range(0, len(samples), ch)]
            norm = [s / 32768.0 for s in samples]
        else:
            norm = []
    else:
        return 0, 0, 0, 0.0, 0.0, 0.0, -99.9, -99.9, float("nan")

    peak = max((abs(x) for x in norm), default=0.0)
    peak_db = 20 * math.log10(peak) if peak > 0 else -99.9

    win = max(1, sr // 100)  # 10ms window
    thresh = 0.01  # -40 dBFS
    win_rms = []
    for i in range(0, len(norm), win):
        seg = norm[i : i + win]
        r = math.sqrt(sum(x * x for x in seg) / len(seg)) if seg else 0.0
        win_rms.append(r)

    first_act = next((i for i, r in enumerate(win_rms) if r >= thresh), len(win_rms))
    last_act = next((i for i in range(len(win_rms) - 1, -1, -1) if win_rms[i] >= thresh), 0)
    lead_s = first_act * (win / sr)
    trail_s = max(0.0, dur - (last_act + 1) * (win / sr))

    act_samples = norm[first_act * win : (last_act + 1) * win]
    act_rms = math.sqrt(sum(x * x for x in act_samples) / len(act_samples)) if act_samples else 0.0
    act_rms_db = 20 * math.log10(act_rms) if act_rms > 0 else -99.9

    p = subprocess.run(
        [ff, "-nostats", "-i", path, "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    m = re.search(r"I:\s*([-\d.]+)\s*LUFS", p.stderr)
    lufs = float(m.group(1)) if m else float("nan")
    return ch, sw * 8, sr, dur, lead_s, trail_s, peak_db, act_rms_db, lufs


def main():
    src_dir = sys.argv[1]
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    files = sorted(glob.glob(os.path.join(src_dir, "*")))
    print(f"Found {len(files)} files in {src_dir}:")

    tpl = unpack_official_bin(os.path.join("data", "official", "vp", "0B_japanese_OTA_V0002.bin"))
    clips_64 = list(tpl["clips"])
    clips_48 = list(tpl["clips"])
    total_dur = 0.0
    act_rms_list = []
    lufs_list = []

    hdr = f"{'File':16s} | {'Format':14s} | {'Dur':5s} | {'Lead':5s} | {'Trail':5s} | {'Peak':6s} | {'ActRMS':7s} | {'LUFS':6s} | {'MP3@64k':7s}"
    print(hdr)
    print("-" * len(hdr))
    for fpath in files:
        if not os.path.isfile(fpath):
            continue
        bn = os.path.basename(fpath)
        ch, bits, sr, dur, lead_s, trail_s, peak_db, act_rms_db, lufs = analyze_audio(fpath, ff)
        total_dur += dur
        act_rms_list.append(act_rms_db)
        if not math.isnan(lufs):
            lufs_list.append(lufs)
        mp3_64 = transcode_to_mp3(fpath, bitrate_kbps=64, strip_id3=True, normalize=False)
        mp3_48 = transcode_to_mp3(fpath, bitrate_kbps=48, strip_id3=True, normalize=False)
        m_idx = re.match(r"prompt_(\d+)", bn)
        if m_idx:
            idx = int(m_idx.group(1))
            if idx < len(clips_64):
                clips_64[idx] = mp3_64
                clips_48[idx] = mp3_48
        print(
            f"{bn:16s} | {sr:5d}Hz {ch}ch {bits:2d}b | {dur:4.2f}s | {lead_s:4.2f}s | {trail_s:4.2f}s | "
            f"{peak_db:6.1f} | {act_rms_db:7.1f} | {lufs:6.1f} | {len(mp3_64):6d}B"
        )

    table_end = 8 + len(clips_64) * 8
    tot_64 = table_end + sum(len(c) for c in clips_64)
    tot_48 = table_end + sum(len(c) for c in clips_48)
    # Plan B: 13 daily prompts @ 64k, 4 rare assistant prompts (09/21/25/28) @ 32k
    clips_plan_b = list(clips_64)
    for fpath in files:
        if not os.path.isfile(fpath):
            continue
        m_idx = re.match(r"prompt_(\d+)", os.path.basename(fpath))
        if m_idx and int(m_idx.group(1)) in {9, 21, 25, 28}:
            clips_plan_b[int(m_idx.group(1))] = transcode_to_mp3(fpath, bitrate_kbps=32, strip_id3=True, normalize=False)
    tot_b = table_end + sum(len(c) for c in clips_plan_b)
    print("-" * len(hdr))
    print(f"Total custom speech duration : {total_dur:.2f}s")
    if act_rms_list:
        print(f"Active RMS range             : {min(act_rms_list):.1f} to {max(act_rms_list):.1f} dBFS (spread {max(act_rms_list)-min(act_rms_list):.1f} dB)")
    if lufs_list:
        print(f"Integrated LUFS range        : {min(lufs_list):.1f} to {max(lufs_list):.1f} LUFS (spread {max(lufs_list)-min(lufs_list):.1f} LU)")
    print(f"Packed 512KiB @ 64kbps (all) : {tot_64} / {IMAGE_SIZE} B (free: {IMAGE_SIZE - tot_64:+d} B)")
    print(f"Packed 512KiB Plan B (64/32k): {tot_b} / {IMAGE_SIZE} B (free: {IMAGE_SIZE - tot_b:+d} B)")
    print(f"Packed 512KiB @ 48kbps (all) : {tot_48} / {IMAGE_SIZE} B (free: {IMAGE_SIZE - tot_48:+d} B)")

    print("\n=== Tail Decay Envelope Check (last 400ms, 20ms bins, dBFS; watch for abrupt >25 dB drop) ===")
    for sample_name in ("prompt_00.wav", "prompt_03.wav", "prompt_04.wav", "prompt_06.wav", "prompt_15.wav"):
        sp = os.path.join(src_dir, sample_name)
        if not os.path.exists(sp):
            continue
        with wave.open(sp, "rb") as w:
            sr, nf = w.getframerate(), w.getnframes()
            raw = w.readframes(nf)
        s = [x / 32768.0 for x in struct.unpack(f"<{nf}h", raw)]
        step = sr // 50
        tail = s[max(0, nf - int(sr * 0.50)) :]
        dbs = []
        for i in range(0, len(tail), step):
            seg = tail[i : i + step]
            r = math.sqrt(sum(x * x for x in seg) / len(seg))
            db = 20 * math.log10(r) if r > 1e-6 else -99.0
            dbs.append(f"{db:5.1f}")
        print(f"  {sample_name}: " + " ".join(dbs[-18:]))

    print("\n=== Official 0B_japanese Reference Loudness (for volume matching) ===")
    for s in [0, 3, 6, 15, 18]:
        op = os.path.join("data", "unpacked", "0B_japanese_OTA_V0002", f"prompt_{s:02d}.mp3")
        p = subprocess.run([ff, "-nostats", "-i", op, "-af", "ebur128=framelog=quiet", "-f", "null", "-"], capture_output=True, text=True)
        m_i = re.search(r"I:\s*([-\d.]+)\s*LUFS", p.stderr)
        p2 = subprocess.run([ff, "-nostats", "-i", op, "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
        m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", p2.stderr)
        m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", p2.stderr)
        print(
            f"  official prompt_{s:02d}: I={m_i.group(1) if m_i else '?'} LUFS | "
            f"mean={m_mean.group(1) if m_mean else '?'} dB | max={m_max.group(1) if m_max else '?'} dB"
        )


if __name__ == "__main__":
    main()
