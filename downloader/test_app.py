from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as downloader_app


class MetadataAndPathTests(unittest.TestCase):
    def test_parse_track_metadata_splits_artist_and_strips_noise(self):
        artist, title = downloader_app.parse_track_metadata(
            "Legião Urbana - Tempo Perdido (Clipe Oficial) [HD]",
            "LegiaoUrbanaVEVO",
        )
        self.assertEqual(artist, "Legião Urbana")
        self.assertEqual(title, "Tempo Perdido")

    def test_parse_track_metadata_strips_topic_suffix_from_channel(self):
        artist, title = downloader_app.parse_track_metadata(
            "Bohemian Rhapsody (Official Audio)",
            "Queen - Topic",
        )
        self.assertEqual(artist, "Queen")
        self.assertEqual(title, "Bohemian Rhapsody")

    def test_sanitize_filename_removes_unsafe_chars_and_traversal(self):
        self.assertEqual(
            downloader_app.sanitize_filename('../AC/DC: "Back*In?Black"', "fallback"),
            "ACDC BackInBlack",
        )
        self.assertEqual(downloader_app.sanitize_filename("...", "Desconhecido"), "Desconhecido")

    def test_build_output_path_stays_inside_music_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            music_dir = Path(tmp)
            out = downloader_app.build_output_path(music_dir, "../../etc", "../passwd", "opus")
            self.assertIn(music_dir.resolve(), out.parents)
            self.assertEqual(out.suffix, ".opus")
            self.assertEqual(out.parent.name, "etc")
            self.assertEqual(out.name, "passwd.opus")

    def test_format_duration(self):
        self.assertEqual(downloader_app.format_duration(215), "3:35")
        self.assertEqual(downloader_app.format_duration(3661), "1:01:01")
        self.assertEqual(downloader_app.format_duration(None), "")


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(downloader_app.app)
        with downloader_app.jobs_lock:
            downloader_app.jobs.clear()

    def test_health_and_index(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "ok")

        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("minhasMusicas", page.text)

    @patch("app._search_sync")
    def test_search_returns_items(self, mock_search):
        mock_search.return_value = [
            {
                "id": "abc123",
                "url": "https://www.youtube.com/watch?v=abc123",
                "raw_title": "Artista - Musica (Official Video)",
                "channel": "Artista",
                "artist": "Artista",
                "title": "Musica",
                "duration": 180,
                "duration_text": "3:00",
                "thumbnail": "https://i.ytimg.com/vi/abc123/hqdefault.jpg",
            }
        ]
        res = self.client.get("/api/search", params={"q": "Artista Musica"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()["items"]), 1)
        mock_search.assert_called_once_with("Artista Musica", 10)

    def test_download_rejects_invalid_url(self):
        res = self.client.post(
            "/api/download",
            json={"url": "file:///etc/passwd", "artist": "A", "title": "B"},
        )
        self.assertEqual(res.status_code, 400)

    @patch.object(downloader_app.executor, "submit")
    def test_download_enqueue_list_and_clear(self, mock_submit):
        res = self.client.post(
            "/api/download",
            json={
                "url": "https://www.youtube.com/watch?v=abc123",
                "artist": "Legião Urbana",
                "title": "Tempo Perdido",
            },
        )
        self.assertEqual(res.status_code, 200)
        job_id = res.json()["id"]
        mock_submit.assert_called_once()

        listed = self.client.get("/api/downloads").json()["items"]
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["id"], job_id)

        with downloader_app.jobs_lock:
            downloader_app.jobs[job_id].status = "done"

        cleared = self.client.post("/api/downloads/clear")
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.json()["removed"], 1)
        self.assertEqual(self.client.get("/api/downloads").json()["items"], [])


if __name__ == "__main__":
    unittest.main()
