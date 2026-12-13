"""Local metadata, OCR, and timecoded speech extraction."""

import argparse
import csv
import hashlib
import io
import json
import subprocess
import tempfile
from pathlib import Path

from .intake import hash_file


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, timeout=180).stdout


def metadata_value(value):
    if isinstance(value, bytes):
        return {"bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}
    if isinstance(value, dict):
        return {str(key): metadata_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [metadata_value(item) for item in value]
    if isinstance(value, (str, float, int)) or value is None:
        return value
    return str(value)


def photo_metadata(path):
    from PIL import ExifTags, Image

    with Image.open(path) as image:
        exif = image.getexif()
        output = {ExifTags.TAGS.get(key, str(key)): metadata_value(value) for key, value in exif.items()}
        for key in (34665, 34853):
            if key in exif:
                tag_names = ExifTags.GPSTAGS if key == 34853 else ExifTags.TAGS
                output[ExifTags.TAGS[key]] = {
                    tag_names.get(field, str(field)): metadata_value(value)
                    for field, value in exif.get_ifd(key).items()
                }
        return {"format": image.format, "size": image.size, "exif": output,
                "frame_count": getattr(image, "n_frames", 1)}


def photo_ocr(path):
    from PIL import Image, ImageOps

    with Image.open(path) as image, tempfile.TemporaryDirectory() as directory:
        oriented = Path(directory) / "oriented.png"
        ImageOps.exif_transpose(image).convert("RGB").save(oriented)
        data = command("tesseract", str(oriented), "stdout", "-l", "eng", "tsv").decode()
    return [
        {"text": row["text"], "confidence": float(row["conf"]),
         "region": [int(row[key]) for key in ("left", "top", "width", "height")]}
        for row in csv.DictReader(io.StringIO(data), delimiter="\t")
        if row["level"] == "5" and row["text"].strip()
    ]


def probe(path):
    return json.loads(command("ffprobe", "-v", "error", "-show_format", "-show_streams",
                              "-of", "json", str(path)))


def transcribe(path, stream):
    from pocketsphinx import Decoder

    stream_index = stream["index"]
    start = float(stream.get("start_time", 0))
    with tempfile.TemporaryDirectory() as directory:
        pcm = Path(directory) / "speech.pcm"
        command("ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", f"0:{stream_index}",
                "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "s16le", str(pcm))
        decoder = Decoder(samprate=16000, frate=100, loglevel="ERROR")
        decoder.start_utt()
        with pcm.open("rb") as audio:
            for chunk in iter(lambda: audio.read(32000), b""):
                decoder.process_raw(chunk, no_search=False, full_utt=False)
        decoder.end_utt()
        duration = pcm.stat().st_size / 32000
    words = [
        {"word": segment.word, "start_seconds": round(start + segment.start_frame / 100, 3),
         "end_seconds": round(start + min(duration, (segment.end_frame + 1) / 100), 3)}
        for segment in (decoder.seg() or ())
        if not segment.word.startswith(("<", "["))
    ]
    return {"stream_index": stream_index, "engine": "PocketSphinx en-us",
            "decoded_seconds": duration, "stream_start_seconds": start,
            "text": decoder.hyp().hypstr if decoder.hyp() else "", "words": words,
            "status": "transcribed" if words else "no_words_recognized"}


def extract(path):
    size, digest = hash_file(path)
    result = {"path": str(path), "bytes": size, "sha256": digest, "coverage": {}, "failures": []}

    def run(stage, operation):
        try:
            result[stage] = operation()
            result["coverage"][stage] = "attempted"
        except (OSError, ImportError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            stderr = getattr(error, "stderr", None)
            reason = stderr.decode(errors="replace").strip() if isinstance(stderr, bytes) and stderr else str(error)
            result["failures"].append({"stage": stage, "error": reason})
            result["coverage"][stage] = "failed"

    if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}:
        run("photo_metadata", lambda: photo_metadata(path))
        run("ocr", lambda: photo_ocr(path))
        result["coverage"]["ocr_scope"] = "English, first frame, orientation-normalized pixels"
    else:
        run("stream_metadata", lambda: probe(path))
        metadata = result.get("stream_metadata", {})
        streams = [stream for stream in metadata.get("streams", []) if stream["codec_type"] == "audio"]
        result["audio_streams"] = [stream["index"] for stream in streams]
        for stream in streams:
            run(f"transcript_{stream['index']}", lambda: transcribe(path, stream))
        if not streams:
            result["coverage"]["transcription"] = "no_audio_stream_detected" if metadata else "probe_failed"
        if any(stream["codec_type"] == "video" for stream in metadata.get("streams", [])):
            result["coverage"]["visual_video"] = "not_extracted"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    args = parser.parse_args()
    result = extract(args.sample)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
