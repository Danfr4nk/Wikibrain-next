import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

from wikibrain.media import command, extract


class MediaTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    @unittest.skipUnless(shutil.which("tesseract") and importlib.util.find_spec("PIL"), "OCR dependencies absent")
    def test_jpeg_exif_and_ocr_locate_generated_sign(self):
        from PIL import Image, ImageDraw, ImageFont

        path = self.root / "sign.jpg"
        sign = Image.new("RGB", (800, 180), "white")
        font = ImageFont.truetype("DejaVuSans.ttf", 72)
        ImageDraw.Draw(sign).text((45, 35), "COBALT TEACUP", fill="black", font=font)
        exif = sign.getexif()
        exif[306] = "2026:09:09 12:00:00"
        exif[34853] = {1: "N", 2: (40.0, 10.0, 0.0), 3: "W", 4: (75.0, 0.0, 0.0)}
        sign.save(path, exif=exif)
        report = extract(path)
        self.assertEqual(report["failures"], [])
        self.assertEqual(report["photo_metadata"]["exif"]["DateTime"], "2026:09:09 12:00:00")
        self.assertEqual(report["photo_metadata"]["exif"]["GPSInfo"]["GPSLatitudeRef"], "N")
        self.assertEqual([word["text"] for word in report["ocr"]], ["COBALT", "TEACUP"])
        self.assertTrue(all(word["region"][2] > 0 for word in report["ocr"]))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe")
                         and importlib.util.find_spec("pocketsphinx"), "Transcription dependencies absent")
    def test_speech_is_timestamped_in_audio_and_video(self):
        audio = self.root / "speech.wav"
        video = self.root / "speech.mp4"
        command("ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "flite=text=hello world this is a test:voice=slt", str(audio))
        command("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=160x120:r=10",
                "-i", str(audio), "-shortest", "-c:v", "mpeg4", "-c:a", "aac", str(video))
        for path in (audio, video):
            with self.subTest(path=path.name):
                report = extract(path)
                self.assertEqual(report["failures"], [])
                transcript = report[f"transcript_{report['audio_streams'][0]}"]
                self.assertIn("test", transcript["text"])
                self.assertTrue(transcript["words"])
                self.assertTrue(all(0 <= word["start_seconds"] < word["end_seconds"] <=
                                    transcript["decoded_seconds"] + 0.001 for word in transcript["words"]))
                if path == video:
                    self.assertEqual(report["coverage"]["visual_video"], "not_extracted")
