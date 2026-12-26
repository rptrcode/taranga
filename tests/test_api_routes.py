"""End-to-end FastAPI TestClient verification for Core, auth, settings, and schedules routes."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
import yaml

from app.core.config import AppConfig
from app.main import create_app


class TestTarangaApiRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

        # Prepare fixture directories and files
        (self.root / "config").mkdir(parents=True)
        (self.root / "web" / "data").mkdir(parents=True)
        (self.root / "fm_archive" / "mysuru").mkdir(parents=True)
        transcript_dir = self.root / "transcripts" / "mysuru"
        transcript_dir.mkdir(parents=True)

        (self.root / "fm_archive" / "mysuru" / "sample.mp3").write_bytes(b"ID3test-audio-bytes")
        (self.root / "web" / "data" / ".extract_cache.json").write_text("{}", encoding="utf-8")
        (self.root / "config" / "stations.yaml").write_text(
            yaml.safe_dump(
                {
                    "stations": {
                        "mysuru": {
                            "display_name": "AIR Mysuru",
                            "name_kn": "ಎಐಆರ್ ಮೈಸೂರು",
                            "icon_svg": "/static/icons/cities/mysuru.svg",
                            "live_stream_url": "https://example.invalid/mysuru.m3u8",
                            "regular_slots": [{"time": "06:30", "kn": "ಚಿಂತನ", "en": "Chintana"}],
                            "weekly_slots": [],
                        }
                    },
                },
                allow_unicode=True,
            ),
            encoding="utf-8",
        )
        (self.root / "config" / "program_headings.yaml").write_text(
            yaml.safe_dump(
                {
                    "common_program_headings": {"ಚಿಂತನ": ["ಚಿಂತನೆ"]},
                    "extra_english_headings": ["Vanitha Vihara", "Chintana"],
                },
                allow_unicode=True,
            ),
            encoding="utf-8",
        )
        (self.root / "config" / "carousel_topics.yaml").write_text(
            yaml.safe_dump(
                {
                    "topics": [
                        {
                            "id": "bhakti",
                            "label": "Bhakti",
                            "label_kn": "ಭಕ್ತಿ",
                            "icon_svg": "/static/icons/topics/bhakti.svg",
                            "accent": "#d97706",
                            "keywords": ["ಚಿಂತನ", "bhakti"],
                        }
                    ]
                },
                allow_unicode=True,
            ),
            encoding="utf-8",
        )
        (self.root / "config" / "tag_translations.yaml").write_text(
            yaml.safe_dump(
                {"tags": {"Bhakti": {"kn": "ಭಕ್ತಿ", "en": "Bhakti"}}},
                allow_unicode=True,
            ),
            encoding="utf-8",
        )
        (self.root / "config" / "ui_strings.yaml").write_text(
            yaml.safe_dump(
                {"kn": {"theme_label": "ಥೀಮ್"}, "en": {"theme_label": "Theme"}},
                allow_unicode=True,
            ),
            encoding="utf-8",
        )
        (self.root / "config" / "app.yaml").write_text(
            yaml.safe_dump({"schedule_extractor": {"input_dir": str(self.root / "transcripts")}}),
            encoding="utf-8",
        )
        (transcript_dir / "2026-04-10_0600_clean_kannada.txt").write_text("ಶುಭೋದಯ", encoding="utf-8")
        (transcript_dir / "2026-04-10_0600_english.txt").write_text("Good morning", encoding="utf-8")

        config = AppConfig.from_env(base_dir=self.root)
        app = create_app(config=config, admin_password="test-secret-password")
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _login_admin(self) -> None:
        res = self.client.post("/api/admin/session", json={"password": "test-secret-password"})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["authenticated"])

    def test_core_health_archive_and_api_404(self) -> None:
        index = self.client.get("/")
        self.assertEqual(index.status_code, 200)
        self.assertIn("text/html", index.headers["content-type"])
        self.assertIn("/static/js/app.js", index.text)
        self.assertIn("/manifest.webmanifest", index.text)
        self.assertIn("/static/css/mobile.css", index.text)
        self.assertIn("viewport-fit=cover", index.text)
        self.assertIn("mobile-web-app-capable", index.text)
        self.assertIn("black-translucent", index.text)
        self.assertIn("brand-stage", index.text)
        self.assertIn("brand-wave-primary", index.text)
        self.assertIn("brand-wordmark", index.text)
        self.assertNotIn("brand-icon-bg", index.text)
        self.assertIn("/static/icons/taranga-192.png?v=4", index.text)
        self.assertIn("city-picker-dialog", index.text)
        self.assertIn("carousel-theme-toggle", index.text)
        self.assertIn("carousel-height-toggle", index.text)
        self.assertNotIn("schedule-layout-toggle", index.text)
        self.assertNotIn('id="player-bar"', index.text)
        self.assertIn("offline-banner", index.text)
        self.assertIn("pwa-install-btn", index.text)
        self.assertIn("icon-loading-dots", index.text)
        self.assertIn("icon-playing-eq", index.text)
        self.assertIn("user-scalable=no", index.text)
        self.assertIn("lang-toggle", index.text)
        self.assertIn("admin-settings-panel", index.text)
        self.assertIn("admin-settings-btn", index.text)
        self.assertIn("date-picker-weekdays", index.text)
        self.assertIn("date-picker-day-num", index.text)
        self.assertIn("date-picker-today", index.text)
        self.assertNotIn('id="schedule-view-btn"', index.text)
        self.assertIn("view-fan-toggle", index.text)
        self.assertIn("view-fan-dots", index.text)
        self.assertIn("header-playback-toggle", index.text)
        self.assertIn("live-wave-inner", index.text)
        self.assertIn("favorites-panel", index.text)
        self.assertIn("regular-programs-panel", index.text)
        self.assertIn("tags-panel", index.text)
        self.assertIn('id="archive-audio"', index.text)
        self.assertIn('id="live-audio"', index.text)
        self.assertIn('id="shortcuts-dialog"', index.text)
        self.assertIn('id="app-toast"', index.text)
        self.assertIn('id="on-now-panel"', index.text)
        self.assertIn('id="history-panel"', index.text)

        manifest = self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest.status_code, 200)
        self.assertIn("manifest+json", manifest.headers["content-type"])
        self.assertEqual(manifest.headers["cache-control"], "no-cache")
        manifest_body = manifest.json()
        self.assertEqual(manifest_body["start_url"], "/")
        self.assertEqual(manifest_body["display"], "standalone")
        self.assertEqual(manifest_body["display_override"], ["standalone", "minimal-ui"])
        self.assertTrue(manifest_body["icons"])

        ui_motion = self.client.get("/static/js/core/uiMotion.js")
        self.assertEqual(ui_motion.status_code, 200)
        self.assertEqual(ui_motion.headers.get("cache-control"), "no-cache")
        self.assertIn("initBrandWaveAnimation", ui_motion.text)
        self.assertIn("bindAnimatedDialog", ui_motion.text)
        self.assertIn("bindAnimatedDrawer", ui_motion.text)

        settings_res = self.client.get("/api/settings")
        self.assertEqual(settings_res.status_code, 200)
        self.assertEqual(settings_res.json()["settings"].get("default_station"), "mysuru")
        self.assertEqual(settings_res.json()["settings"].get("ui_transition_style"), "unfold")
        self.assertEqual(settings_res.json()["settings"].get("ui_transition_seconds"), "1.0")

        brand_svg = self.client.get("/static/icons/taranga-icon.svg")
        self.assertEqual(brand_svg.status_code, 200)
        self.assertIn("ತರಂಗ", brand_svg.text)
        self.assertIn("goldWave", brand_svg.text)

        for icon_size in ("180", "192", "512"):
            icon_png = self.client.get(f"/static/icons/taranga-{icon_size}.png")
            self.assertEqual(icon_png.status_code, 200)
            self.assertIn("image/png", icon_png.headers["content-type"])

        mobile_css = self.client.get("/static/css/mobile.css")
        self.assertEqual(mobile_css.status_code, 200)
        self.assertEqual(mobile_css.headers.get("cache-control"), "no-cache")
        self.assertIn("@media (max-width: 640px)", mobile_css.text)

        carousel_css = self.client.get("/static/css/carousel.css")
        self.assertEqual(carousel_css.status_code, 200)
        self.assertEqual(carousel_css.headers.get("cache-control"), "no-cache")
        self.assertIn('data-carousel-theme="retro"', carousel_css.text)

        city_svg = self.client.get("/static/icons/cities/mysuru.svg")
        self.assertEqual(city_svg.status_code, 200)
        self.assertIn("image/svg+xml", city_svg.headers["content-type"])

        topic_svg = self.client.get("/static/icons/topics/bhakti.svg")
        self.assertEqual(topic_svg.status_code, 200)
        self.assertIn("image/svg+xml", topic_svg.headers["content-type"])

        touch_js = self.client.get("/static/js/core/touchGestures.js")
        self.assertEqual(touch_js.status_code, 200)
        self.assertEqual(touch_js.headers.get("cache-control"), "no-cache")
        self.assertIn("bindHorizontalSwipe", touch_js.text)
        self.assertIn("preventPinchZoom", touch_js.text)

        date_js = self.client.get("/static/js/core/dateFormat.js")
        self.assertEqual(date_js.status_code, 200)
        self.assertEqual(date_js.headers.get("cache-control"), "no-cache")
        self.assertIn("formatShortDate", date_js.text)

        lang_js = self.client.get("/static/js/core/langFilter.js")
        self.assertEqual(lang_js.status_code, 200)
        self.assertEqual(lang_js.headers.get("cache-control"), "no-cache")
        self.assertIn("resolveStrictTagLabel", lang_js.text)

        ui_strings_js = self.client.get("/static/js/core/uiStrings.js")
        self.assertEqual(ui_strings_js.status_code, 200)
        self.assertIn("applyUiStrings", ui_strings_js.text)

        inline_player_js = self.client.get("/static/js/core/inlineCardPlayer.js")
        self.assertEqual(inline_player_js.status_code, 200)
        self.assertIn("buildInlineCardPlayer", inline_player_js.text)

        apple_icon = self.client.get("/static/icons/taranga-180.png")
        self.assertEqual(apple_icon.status_code, 200)
        self.assertTrue(apple_icon.content.startswith(b"\x89PNG"))

        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")
        self.assertIn("transcripts_dir", health.json())

        audio = self.client.get("/archive/mysuru/sample.mp3")
        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio.headers["content-type"], "audio/mpeg")
        self.assertEqual(audio.content, b"ID3test-audio-bytes")

        head_audio = self.client.head("/archive/mysuru/sample.mp3")
        self.assertEqual(head_audio.status_code, 200)
        self.assertEqual(head_audio.headers["accept-ranges"], "bytes")

        ranged_audio = self.client.get(
            "/archive/mysuru/sample.mp3",
            headers={"Range": "bytes=0-2"},
        )
        self.assertEqual(ranged_audio.status_code, 206)
        self.assertEqual(ranged_audio.content, b"ID3")

        sw = self.client.get("/sw.js")
        self.assertEqual(sw.status_code, 200)
        self.assertIn("javascript", sw.headers["content-type"])
        self.assertEqual(sw.headers["cache-control"], "no-cache")
        self.assertIn("taranga-shell-v23", sw.text)
        self.assertIn("/static/js/", sw.text)
        self.assertIn('request.headers.has("range")', sw.text)
        self.assertIn("/static/icons/taranga-artwork.png?v=1", sw.text)

        artwork_png = self.client.get("/static/icons/taranga-artwork.png")
        self.assertEqual(artwork_png.status_code, 200)
        self.assertIn("image/png", artwork_png.headers["content-type"])
        self.assertTrue(artwork_png.content.startswith(b"\x89PNG"))

        resilience_js = self.client.get("/static/js/modules/player/playerResilience.js")
        self.assertEqual(resilience_js.status_code, 200)
        self.assertEqual(resilience_js.headers.get("cache-control"), "no-cache")
        self.assertIn("ANDROID_HLS_CONFIG", resilience_js.text)
        self.assertIn("attachHlsErrorRecovery", resilience_js.text)
        self.assertIn("createPlaybackResilience", resilience_js.text)

        player_sync_js = self.client.get("/static/js/modules/player/playerSync.js")
        self.assertEqual(player_sync_js.status_code, 200)
        self.assertEqual(player_sync_js.headers.get("cache-control"), "no-cache")
        self.assertIn("buildMediaArtwork", player_sync_js.text)

        missing_api = self.client.get("/api/does-not-exist")
        self.assertEqual(missing_api.status_code, 404)

    def test_auth_session_presence_and_now_playing(self) -> None:
        status_before = self.client.get("/api/admin/session")
        self.assertEqual(status_before.status_code, 200)
        self.assertFalse(status_before.json()["authenticated"])

        # Admin-only route blocked before login
        self.assertEqual(self.client.get("/api/admin/now-playing").status_code, 401)

        # Public presence heartbeat succeeds
        presence = self.client.post(
            "/api/presence",
            json={
                "browser_id": "a" * 32,
                "window_id": "b" * 32,
                "is_page": True,
                "playing": True,
                "recordings": ["mysuru/sample.mp3"],
            },
        )
        self.assertEqual(presence.status_code, 200)
        self.assertEqual(presence.json()["open_pages"], 1)
        self.assertEqual(presence.json()["playing_users"], 1)

        self._login_admin()

        rename = self.client.put(
            "/api/admin/listener-name",
            json={"browser_id": "a" * 32, "display_name": "Living Room"},
        )
        self.assertEqual(rename.status_code, 200)
        self.assertEqual(rename.json()["display_name"], "Living Room")

        now_playing = self.client.get("/api/admin/now-playing")
        self.assertEqual(now_playing.status_code, 200)
        self.assertEqual(now_playing.json()["profiles"][0]["display_name"], "Living Room")

        logout = self.client.delete("/api/admin/session")
        self.assertEqual(logout.status_code, 200)
        self.assertFalse(logout.json()["authenticated"])

    def test_presence_username_tracking_and_validation(self) -> None:
        # Missing both username and browser_id is rejected
        invalid = self.client.post(
            "/api/presence",
            json={
                "username": "   ",
                "window_id": "c" * 32,
                "is_page": True,
                "playing": False,
            },
        )
        self.assertEqual(invalid.status_code, 422)

        # Username-only presence heartbeat succeeds
        presence = self.client.post(
            "/api/presence",
            json={
                "username": "Suresh",
                "window_id": "d" * 32,
                "is_page": True,
                "playing": True,
                "recordings": ["mysuru/sample.mp3"],
            },
        )
        self.assertEqual(presence.status_code, 200)
        self.assertEqual(presence.json()["open_pages"], 1)
        self.assertEqual(presence.json()["playing_users"], 1)

        self._login_admin()
        now_playing = self.client.get("/api/admin/now-playing")
        self.assertEqual(now_playing.status_code, 200)
        body = now_playing.json()
        self.assertEqual(body["profiles"][0]["username"], "Suresh")
        self.assertEqual(body["profiles"][0]["display_name"], "Suresh")
        self.assertEqual(body["recordings"][0]["usernames"], ["Suresh"])

    def test_settings_guest_redaction_and_admin_mutations(self) -> None:
        self.assertEqual(self.client.put("/api/settings", json={"settings": {"theme": "dark"}}).status_code, 401)

        self._login_admin()
        updated = self.client.put(
            "/api/settings",
            json={"settings": {"theme": "light", "hidden_tags": '["Internal"]'}},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["settings"]["theme"], "light")
        self.assertIn("hidden_tags", updated.json()["settings"])

        # Logout and verify guest redaction
        self.client.delete("/api/admin/session")
        guest = self.client.get("/api/settings")
        self.assertEqual(guest.status_code, 200)
        self.assertNotIn("hidden_tags", guest.json()["settings"])

        # Re-login and reset (hidden_tags preserved)
        self._login_admin()
        reset = self.client.post("/api/settings/reset")
        self.assertEqual(reset.status_code, 200)
        self.assertEqual(reset.json()["settings"]["theme"], "dark")
        self.assertEqual(reset.json()["settings"]["hidden_tags"], '["Internal"]')

    def test_schedules_catalog_data_json_and_admin_transcripts(self) -> None:
        catalog = self.client.get("/api/program-catalog")
        self.assertEqual(catalog.status_code, 200)
        body = catalog.json()
        self.assertIn("mysuru", body["stations"])
        self.assertEqual(body["common_program_headings"]["ಚಿಂತನ"], ["ಚಿಂತನೆ"])
        self.assertEqual(body["extra_english_headings"], ["Vanitha Vihara", "Chintana"])
        self.assertEqual(body["carousel_topics"][0]["id"], "bhakti")
        self.assertEqual(body["carousel_topics"][0]["label_kn"], "ಭಕ್ತಿ")
        self.assertEqual(body["tag_translations"]["Bhakti"], {"kn": "ಭಕ್ತಿ", "en": "Bhakti"})
        self.assertEqual(body["ui_strings"]["kn"]["theme_label"], "ಥೀಮ್")

        stations_json = self.client.get("/data/stations.json")
        self.assertEqual(stations_json.status_code, 200)
        self.assertEqual(stations_json.json()["stations"][0]["id"], "mysuru")
        self.assertEqual(
            stations_json.json()["stations"][0]["icon_svg"],
            "/static/icons/cities/mysuru.svg",
        )
        self.assertEqual(
            stations_json.json()["stations"][0]["live_stream_url"],
            "https://example.invalid/mysuru.m3u8",
        )

        # Dotfiles must not be exposed
        self.assertEqual(self.client.get("/data/.extract_cache.json").status_code, 404)

        # Transcripts require admin
        self.assertEqual(self.client.get("/api/schedule-transcripts").status_code, 401)
        self.assertEqual(
            self.client.get(
                "/api/schedule-transcript",
                params={"station_id": "mysuru", "source": "2026-04-10_0600_english.txt"},
            ).status_code,
            401,
        )

        self._login_admin()
        listing = self.client.get("/api/schedule-transcripts", params={"station_id": "mysuru"})
        self.assertEqual(listing.status_code, 200)
        transcripts = listing.json()["transcripts"]
        self.assertEqual(len(transcripts), 1)
        self.assertEqual(transcripts[0]["date"], "2026-04-10")
        self.assertEqual(
            transcripts[0]["variants"],
            {
                "kn": "2026-04-10_0600_clean_kannada.txt",
                "en": "2026-04-10_0600_english.txt",
            },
        )

        # Both primary endpoint and legacy alias work
        kn_res = self.client.get(
            "/api/schedule-transcript",
            params={"station_id": "mysuru", "source": "2026-04-10_0600_clean_kannada.txt"},
        )
        self.assertEqual(kn_res.status_code, 200)
        self.assertEqual(kn_res.json()["text"], "ಶುಭೋದಯ")

        alias_res = self.client.get(
            "/api/clean-kannada-schedule",
            params={"station_id": "mysuru", "source": "2026-04-10_0600_english.txt"},
        )
        self.assertEqual(alias_res.status_code, 200)
        self.assertEqual(alias_res.json()["text"], "Good morning")

    def test_favorites_api_crud_and_auth(self) -> None:
        # Guest can read shared favorites, but cannot mutate
        self.assertEqual(self.client.get("/api/favorites").status_code, 200)
        self.assertEqual(
            self.client.post(
                "/api/favorites",
                json={"station_id": "mysuru", "schedule_date": "2026-04-10", "slot_time": "08:00"},
            ).status_code,
            401,
        )

        self._login_admin()
        created = self.client.post(
            "/api/favorites",
            json={
                "station_id": "mysuru",
                "station_name": "Mysuru",
                "schedule_date": "2026-04-10",
                "slot_time": "08:00",
                "program_kn": "ಭಕ್ತಿಗೀತೆ",
            },
        )
        self.assertEqual(created.status_code, 201)
        self.assertTrue(created.json()["favorited"])
        self.assertEqual(created.json()["keys"], ["mysuru|2026-04-10|08:00"])

        toggled = self.client.post(
            "/api/favorites/toggle",
            json={"station_id": "mysuru", "schedule_date": "2026-04-10", "slot_time": "08:00"},
        )
        self.assertEqual(toggled.status_code, 200)
        self.assertFalse(toggled.json()["favorited"])

        # Re-add then delete via query params
        self.client.post(
            "/api/favorites",
            json={"station_id": "mysuru", "schedule_date": "2026-04-10", "slot_time": "08:00"},
        )
        deleted = self.client.delete(
            "/api/favorites",
            params={"station_id": "mysuru", "schedule_date": "2026-04-10", "slot_time": "08:00"},
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["removed"])
        self.assertEqual(deleted.json()["keys"], [])

    def test_tags_rules_exclusions_rename_and_guest_redaction(self) -> None:
        (self.root / "web" / "data" / "mysuru.json").write_text(
            json.dumps(
                {
                    "station_id": "mysuru",
                    "station_name": "Mysuru",
                    "days": [
                        {
                            "date": "2026-04-10",
                            "slots": [
                                {
                                    "time": "08:00",
                                    "program_kn": "ಚಿಂತನ",
                                    "program_en": "Chintana",
                                    "archive_files": [],
                                }
                            ],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        # Guest cannot mutate tags or read admin-only rules/exclusions
        self.assertEqual(self.client.get("/api/tag-rules").status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/tags",
                json={"station_id": "mysuru", "schedule_date": "2026-04-10", "slot_time": "08:00", "tag": "Music"},
            ).status_code,
            401,
        )

        self._login_admin()
        # Hide "Internal" for guests via settings
        self.client.put("/api/settings", json={"settings": {"hidden_tags": '["Internal"]'}})

        added = self.client.post(
            "/api/tags",
            json={
                "station_id": "mysuru",
                "schedule_date": "2026-04-10",
                "slot_time": "08:00",
                "tag": "Music, Internal",
                "program_kn": "ಚಿಂತನ",
            },
        )
        self.assertEqual(added.status_code, 201)

        # Create + preview + update + delete auto-tag rule
        preview = self.client.post(
            "/api/tag-rules/preview",
            json={"tag": "Chintana", "keywords": "ಚಿಂತನ"},
        )
        self.assertEqual(preview.status_code, 200)
        self.assertGreaterEqual(preview.json()["match_count"], 1)

        rule_res = self.client.post(
            "/api/tag-rules",
            json={"tag": "Chintana", "keywords": "ಚಿಂತನ"},
        )
        self.assertEqual(rule_res.status_code, 201)
        rule_id = rule_res.json()["rule"]["id"]

        updated = self.client.put(f"/api/tag-rules/{rule_id}", json={"enabled": True, "time_tolerance_min": 10})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["rule"]["time_tolerance_min"], 10)

        # Rename Music -> Sangeetha
        renamed = self.client.post("/api/tags/rename", json={"old_tag": "Music", "new_tag": "Sangeetha"})
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.json()["programs_updated"], 1)

        # Verify guest redaction of Internal tag
        self.client.delete("/api/admin/session")
        guest_tags = self.client.get("/api/tags")
        self.assertEqual(guest_tags.status_code, 200)
        tag_names = {t["tag"] for t in guest_tags.json()["tags"]}
        self.assertIn("Sangeetha", tag_names)
        self.assertNotIn("Internal", tag_names)

        # Re-login and test exclusion + cleanup
        self._login_admin()
        excl = self.client.post(
            "/api/tag-exclusions",
            json={"station_id": "mysuru", "schedule_date": "2026-04-10", "slot_time": "08:00", "tag": "Chintana"},
        )
        self.assertEqual(excl.status_code, 200)
        self.assertEqual(len(self.client.get("/api/tag-exclusions").json()["exclusions"]), 1)

        self.assertEqual(self.client.delete(f"/api/tag-rules/{rule_id}").status_code, 200)
        cleaned = self.client.post("/api/tag-exclusions/cleanup")
        self.assertEqual(cleaned.status_code, 200)
        self.assertEqual(cleaned.json()["removed"], 1)

    def test_regular_programs_yaml_only_and_tags_integration(self) -> None:
        reg_dir = self.root / "config" / "regular_programs"
        reg_dir.mkdir(parents=True, exist_ok=True)
        (reg_dir / "mysuru.yaml").write_text(
            "\n".join(
                [
                    "station_id: mysuru",
                    "programs:",
                    '  - time: "06:30"',
                    "    title:",
                    '      kn: "ಚಿಂತನ"',
                    '      en: "Chintana"',
                    "    tags: [Bhakti, SecretTag]",
                    '  - time: "09:00"',
                    "    title:",
                    '      kn: "ವನಿತಾ ವಿಹಾರ"',
                    '      en: "Vanitha Vihara"',
                ]
            ),
            encoding="utf-8",
        )
        (self.root / "web" / "data" / "mysuru.json").write_text(
            json.dumps(
                {
                    "station": {"id": "mysuru", "name": "AIR Mysuru"},
                    "regular_programs": [
                        {
                            "time": "06:30",
                            "program": {"kn": "ಚಿಂತನ", "en": "Chintana", "rom": ""},
                            "dates": ["2026-04-10"],
                            "days_count": 1,
                        },
                        {
                            "time": "06:30",
                            "program": {"kn": "ಇಂದು ಚಿಂತನ", "en": "Chintana", "rom": ""},
                            "dates": ["2026-04-11"],
                            "days_count": 1,
                        },
                    ],
                    "days": {
                        "2026-04-10": {
                            "slots": [
                                {"time": "06:30", "program": {"kn": "ಚಿಂತನ\nಭಕ್ತಿ", "en": "Chintana"}, "archive_files": []},
                                {"time": "09:00", "program": {"kn": "ವನಿತಾ ವಿಹಾರ", "en": "Vanitha Vihara"}, "archive_files": []},
                            ]
                        },
                        "2026-04-11": {
                            "slots": [
                                {"time": "06:30", "program": {"kn": "ಇಂದು ಚಿಂತನ\nಶುಭೋದಯ", "en": "Chintana"}, "archive_files": []},
                            ]
                        },
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        # Write/cleanup endpoints no longer exist (YAML-only)
        self.assertEqual(self.client.get("/api/regular-programs/cleanup").status_code, 404)
        self.assertIn(
            self.client.put("/api/regular-programs", json={"station_id": "mysuru", "slot_time": "06:30"}).status_code,
            (404, 405),
        )

        # Public GET /api/regular-programs unifies the two 06:30 variants under YAML Chintana
        listed = self.client.get("/api/regular-programs", params={"station_id": "mysuru"})
        self.assertEqual(listed.status_code, 200)
        by_time = {item["time"]: item for item in listed.json()["programs"]}
        self.assertEqual(len(by_time), 2)
        self.assertEqual(by_time["06:30"]["dates"], ["2026-04-10", "2026-04-11"])
        # Default Kannada title tag applied to 09:00 when `tags:` is omitted
        self.assertEqual(by_time["09:00"]["tags"], ["ವನಿತಾ ವಿಹಾರ"])

        # Admin sees YAML tags in GET /api/tags and can suppress a single date via exclusion
        self._login_admin()
        self.client.put("/api/settings", json={"settings": {"hidden_tags": '["SecretTag"]'}})
        admin_tags = self.client.get("/api/tags").json()
        self.assertIn("Bhakti", admin_tags["by_program"]["mysuru|2026-04-10|06:30"])
        self.assertIn("SecretTag", admin_tags["by_program"]["mysuru|2026-04-10|06:30"])
        self.assertIn("ವನಿತಾ ವಿಹಾರ", admin_tags["by_program"]["mysuru|2026-04-10|09:00"])

        removed = self.client.request(
            "DELETE",
            "/api/tags",
            json={
                "station_id": "mysuru",
                "schedule_date": "2026-04-10",
                "slot_time": "06:30",
                "tag": "Bhakti",
            },
        )
        self.assertEqual(removed.status_code, 200)
        self.assertTrue(removed.json()["suppressed_auto"])
        after_excl = self.client.get("/api/tags").json()
        self.assertNotIn("Bhakti", after_excl["by_program"]["mysuru|2026-04-10|06:30"])
        self.assertIn("Bhakti", after_excl["by_program"]["mysuru|2026-04-11|06:30"])

        # Guest redaction strips SecretTag from GET /api/regular-programs and GET /api/tags
        self.client.delete("/api/admin/session")
        guest_reg = self.client.get("/api/regular-programs", params={"station_id": "mysuru"}).json()
        guest_by_time = {item["time"]: item for item in guest_reg["programs"]}
        self.assertIn("Bhakti", guest_by_time["06:30"]["tags"])
        self.assertNotIn("SecretTag", guest_by_time["06:30"]["tags"])
        guest_tags = self.client.get("/api/tags").json()
        self.assertNotIn("SecretTag", guest_tags["by_program"].get("mysuru|2026-04-11|06:30", []))

    def test_telegram_status_and_send_now_admin_routes(self) -> None:
        self.assertEqual(self.client.get("/api/telegram/status").status_code, 401)
        self.assertEqual(self.client.post("/api/telegram/send-now").status_code, 401)

        self._login_admin()
        status = self.client.get("/api/telegram/status")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["interval_seconds"], 600)

        sent = self.client.post("/api/telegram/send-now")
        self.assertEqual(sent.status_code, 200)
        self.assertIn("reason", sent.json())

    def test_sync_jobs_status_schedules_and_sse_routes(self) -> None:
        # All sync_jobs endpoints require admin auth
        self.assertEqual(self.client.get("/api/system/status").status_code, 401)
        self.assertEqual(self.client.get("/api/colab/usage").status_code, 401)
        self.assertEqual(self.client.get("/api/jobs").status_code, 401)
        self.assertEqual(self.client.get("/api/schedules").status_code, 401)

        self._login_admin()

        status = self.client.get("/api/system/status")
        self.assertEqual(status.status_code, 200)
        self.assertIn("archive", status.json())
        self.assertIn("colab", status.json())

        colab = self.client.get("/api/colab/usage")
        self.assertEqual(colab.status_code, 200)
        self.assertIn("available", colab.json())

        # Create, list, toggle, and delete a staggered 30-min interval schedule
        created = self.client.post(
            "/api/schedules",
            json={
                "name": "Today Live Sync",
                "enabled": True,
                "cadence": "interval",
                "time_hhmm": "07:00",
                "interval_minutes": 30,
                "window_start_hhmm": "07:00",
                "window_end_hhmm": "23:00",
                "rotate_stations": True,
                "params": {
                    "stages": ["pull", "prep", "colab", "extract"],
                    "apply": True,
                    "date_mode": "today",
                    "stations": ["AIR_Mysuru", "AIR_Mangaluru"],
                },
            },
        )
        self.assertEqual(created.status_code, 201)
        sched = created.json()["schedule"]
        self.assertEqual(sched["next_station"], "AIR_Mysuru")

        toggled = self.client.put(f"/api/schedules/{sched['id']}", json={"enabled": False})
        self.assertEqual(toggled.status_code, 200)
        self.assertFalse(toggled.json()["schedule"]["enabled"])

        deleted = self.client.delete(f"/api/schedules/{sched['id']}")
        self.assertEqual(deleted.status_code, 200)

        # Console log validation rejects path traversal
        bad_console = self.client.get("/api/jobs/console/..bad.log/stream")
        self.assertEqual(bad_console.status_code, 400)


if __name__ == "__main__":
    unittest.main()
