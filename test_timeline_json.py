"""
Pruebas automatizadas para exportación de timeline .json sincronizado en TraductorAudio (Issue #1).
"""

import json
import os
import tempfile
import unittest

from transcript_logger import TranscriptLogger


class TestTimelineJsonExport(unittest.TestCase):
    def test_sync_md_json_txt_and_finalize(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = TranscriptLogger(base_dir=tmpdir, auto_init=False)
            md_path = logger.new_session(
                metadata={
                    "audio_source": "loopback",
                    "model_size": "base.en",
                    "latency_mode": "sentence_complete",
                }
            )
            json_path = logger.get_current_json_filepath()
            txt_path = logger.get_current_txt_filepath()
            wav_path = logger.get_current_wav_filepath()

            self.assertTrue(os.path.exists(md_path))
            self.assertTrue(os.path.exists(json_path))
            self.assertTrue(os.path.exists(txt_path))
            self.assertEqual(
                os.path.splitext(md_path)[0],
                os.path.splitext(json_path)[0],
            )
            self.assertEqual(
                os.path.splitext(md_path)[0],
                os.path.splitext(wav_path)[0],
            )

            # Crear WAV simulado para probar detección audio_saved en finalize
            with open(wav_path, "wb") as wf:
                wf.write(b"RIFF" + b"\x00" * 64)

            logger.log_entry(
                "Hablante 1",
                "Good morning team, let us review the telemetry.",
                "Buenos días equipo, revisemos la telemetría.",
                start_sec=1.25,
                end_sec=4.80,
            )
            logger.log_entry(
                "Hablante 2",
                "Everything looks stable and reproducible.",
                "Todo luce estable y reproducible.",
                start_sec=5.10,
                end_sec=8.40,
            )
            # Compatibilidad hacia atrás con llamadas de 3 argumentos
            logger.log_entry(
                "Hablante 2",
                "Let us proceed with deployment.",
                "Procedamos con el despliegue.",
            )

            final_md = logger.finalize_session(duration_sec=10.5, audio_saved=True)
            self.assertEqual(final_md, md_path)

            with open(json_path, "r", encoding="utf-8") as jf:
                data = json.load(jf)

            self.assertEqual(data["app"], "traductor_audio")
            self.assertEqual(data["duration_seconds"], 10.5)
            self.assertEqual(data["total_segments"], 3)
            self.assertEqual(data["audio_file"], os.path.basename(wav_path))
            self.assertEqual(data["markdown_file"], os.path.basename(md_path))
            self.assertEqual(data["speakers"], ["Hablante 1", "Hablante 2"])
            self.assertEqual(data["segments"][0]["start_sec"], 1.25)
            self.assertEqual(data["segments"][0]["end_sec"], 4.8)
            self.assertIn("➔", data["segments"][0]["time_range"])
            self.assertEqual(
                data["segments"][1]["text_en"],
                "Everything looks stable and reproducible.",
            )
            self.assertEqual(
                data["segments"][2]["start_sec"],
                8.4,
            )

            with open(md_path, "r", encoding="utf-8") as mf:
                md_content = mf.read()
            self.assertIn(os.path.basename(json_path), md_content)
            self.assertIn("[00:01 ➔ 00:05]", md_content)


if __name__ == "__main__":
    unittest.main()
