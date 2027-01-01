"""Unit tests for Feature 1 (auth): AuthService, PresenceService, and ListenerNameRepository."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from app.core.exceptions import (
    ServiceUnavailableError,
    TooManyRequestsError,
    UnauthorizedError,
)
from app.modules.auth.repository import (
    FileSystemArchivePathValidator,
    ListenerNameRepository,
    RememberTokenRepository,
)
from app.modules.auth.service import AuthService, PresenceService


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _StubStationIdsProvider:
    def __init__(self, station_ids: set[str]) -> None:
        self._station_ids = station_ids

    def get_station_ids(self) -> set[str]:
        return set(self._station_ids)


class TestAuthService(unittest.TestCase):
    def test_unconfigured_password_raises_503(self) -> None:
        svc = AuthService(None)
        status = svc.get_session_status(None)
        self.assertFalse(status.configured)
        self.assertFalse(status.authenticated)
        with self.assertRaises(ServiceUnavailableError):
            svc.login("secret")

    def test_login_validate_and_logout_lifecycle(self) -> None:
        clock = _FakeClock()
        svc = AuthService("s3cr3t", session_ttl_seconds=60, clock=clock)

        token, _ = svc.login("s3cr3t")
        self.assertTrue(svc.is_authenticated(token))
        self.assertTrue(svc.get_session_status(token).authenticated)

        # Logging in again revokes the previous token.
        token2, _ = svc.login("s3cr3t", previous_token=token)
        self.assertFalse(svc.is_authenticated(token))
        self.assertTrue(svc.is_authenticated(token2))

        # Expiry invalidates token.
        clock.advance(61)
        self.assertFalse(svc.is_authenticated(token2))

        # Explicit logout revokes active token.
        token3, _ = svc.login("s3cr3t")
        svc.logout(token3)
        self.assertFalse(svc.is_authenticated(token3))

    def test_failed_logins_trigger_rate_limit(self) -> None:
        clock = _FakeClock()
        svc = AuthService("correct-pass", clock=clock)

        for _ in range(10):
            with self.assertRaises(UnauthorizedError):
                svc.login("wrong-pass")

        with self.assertRaises(TooManyRequestsError) as ctx:
            svc.login("correct-pass")
        self.assertEqual(ctx.exception.headers.get("Retry-After"), "60")

        # After the 60s window expires, login succeeds again.
        clock.advance(61)
        token, _ = svc.login("correct-pass")
        self.assertTrue(svc.is_authenticated(token))

    def test_remember_token_rotates_and_can_be_revoked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clock = _FakeClock()
            store = RememberTokenRepository(Path(tmp) / "admin_remember_tokens.json")
            svc = AuthService(
                "correct-pass",
                session_ttl_seconds=60,
                remember_ttl_seconds=120,
                clock=clock,
                wall_clock=clock,
                remember_token_store=store,
            )
            session, remember = svc.login("correct-pass", remember=True)
            self.assertIsNotNone(remember)
            self.assertTrue(svc.is_authenticated(session))

            resumed = svc.resume_remembered_session(remember)
            self.assertIsNotNone(resumed)
            resumed_session, rotated_remember = resumed
            self.assertTrue(svc.is_authenticated(resumed_session))
            self.assertIsNone(svc.resume_remembered_session(remember))

            svc.logout(resumed_session, rotated_remember)
            self.assertIsNone(svc.resume_remembered_session(rotated_remember))

    def test_remember_token_survives_auth_service_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "admin_remember_tokens.json"
            clock = _FakeClock()
            first_service = AuthService(
                "correct-pass",
                wall_clock=clock,
                remember_token_store=RememberTokenRepository(state_path),
            )
            _, remember = first_service.login("correct-pass", remember=True)
            self.assertIsNotNone(remember)

            restarted_service = AuthService(
                "correct-pass",
                wall_clock=clock,
                remember_token_store=RememberTokenRepository(state_path),
            )
            resumed = restarted_service.resume_remembered_session(remember)
            self.assertIsNotNone(resumed)
            self.assertTrue(restarted_service.is_authenticated(resumed[0]))


class TestPresenceServiceAndRepository(unittest.TestCase):
    def test_presence_tracking_ttl_and_now_playing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = ListenerNameRepository(root / "listener_names.json")

            archive_dir = root / "archive"
            audio_file = archive_dir / "AIR_Mysuru" / "2026-12-20" / "0600_Chintana.m4a"
            audio_file.parent.mkdir(parents=True, exist_ok=True)
            audio_file.write_bytes(b"fake-m4a")

            clock = _FakeClock()
            svc = PresenceService(
                listener_names=repo,
                archive_validator=FileSystemArchivePathValidator(archive_dir),
                station_ids_provider=_StubStationIdsProvider({"AIR_Mysuru"}),
                ttl_seconds=150.0,
                clock=clock,
            )

            browser_a = "a" * 32
            browser_b = "b" * 32
            win_1 = "1" * 32
            win_2 = "2" * 32

            # Browser A opens two windows playing the same recording -> counts as 2 pages, 1 playing user.
            svc.update_presence(
                browser_id=browser_a,
                window_id=win_1,
                is_page=True,
                playing=True,
                recordings=["AIR_Mysuru/2026-12-20/0600_Chintana.m4a", "../escape.mp3"],
            )
            counts = svc.update_presence(
                browser_id=browser_a,
                window_id=win_2,
                is_page=True,
                playing=True,
                recordings=["AIR_Mysuru/2026-12-20/0600_Chintana.m4a"],
            )
            self.assertEqual(counts.open_pages, 2)
            self.assertEqual(counts.playing_users, 1)

            # Assign display name and verify persistence.
            saved = svc.set_listener_name(browser_a, "  Living Room  ")
            self.assertEqual(saved, "Living Room")

            # Browser B opens an idle page.
            counts = svc.update_presence(
                browser_id=browser_b,
                window_id=win_1,
                is_page=True,
                playing=False,
            )
            self.assertEqual(counts.open_pages, 3)
            self.assertEqual(counts.playing_users, 1)

            snapshot = svc.get_now_playing()
            self.assertEqual(len(snapshot.recordings), 1)
            rec = snapshot.recordings[0]
            self.assertEqual(rec.station_id, "AIR_Mysuru")
            self.assertEqual(rec.filename, "0600_Chintana.m4a")
            self.assertEqual(rec.listeners, 1)
            self.assertEqual(rec.browser_ids, (browser_a,))

            profiles = {p.browser_id: p for p in snapshot.profiles}
            self.assertEqual(profiles[browser_a].display_name, "Living Room")
            self.assertTrue(profiles[browser_a].playing)
            self.assertEqual(profiles[browser_b].display_name, "")
            self.assertFalse(profiles[browser_b].playing)

            # Clearing display name removes it from SQLite.
            self.assertEqual(svc.set_listener_name(browser_a, "   "), "")
            self.assertEqual(repo.get_all(), {})

            # Closing window removes it; advancing past TTL expires all windows.
            svc.update_presence(
                browser_id=browser_a,
                window_id=win_1,
                is_page=True,
                playing=False,
                closed=True,
            )
            clock.advance(151)
            expired_snapshot = svc.get_now_playing()
            self.assertEqual(expired_snapshot.recordings, ())
            self.assertEqual(expired_snapshot.profiles, ())

    def test_presence_tracking_with_username_instead_of_browser_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = ListenerNameRepository(root / "listener_names.json")
            archive_dir = root / "archive"
            audio_file = archive_dir / "AIR_Mysuru" / "2026-12-20" / "0600_Chintana.m4a"
            audio_file.parent.mkdir(parents=True, exist_ok=True)
            audio_file.write_bytes(b"fake-m4a")

            clock = _FakeClock()
            svc = PresenceService(
                listener_names=repo,
                archive_validator=FileSystemArchivePathValidator(archive_dir),
                station_ids_provider=_StubStationIdsProvider({"AIR_Mysuru"}),
                ttl_seconds=150.0,
                clock=clock,
            )

            win_1 = "1" * 32
            win_2 = "2" * 32
            svc.update_presence(
                username="  Ramesh  ",
                window_id=win_1,
                is_page=True,
                playing=True,
                recordings=["AIR_Mysuru/2026-12-20/0600_Chintana.m4a"],
            )
            counts = svc.update_presence(
                username="Ramesh",
                window_id=win_2,
                is_page=True,
                playing=True,
                recordings=["AIR_Mysuru/2026-12-20/0600_Chintana.m4a"],
            )
            self.assertEqual(counts.open_pages, 2)
            self.assertEqual(counts.playing_users, 1)

            snapshot = svc.get_now_playing()
            self.assertEqual(len(snapshot.recordings), 1)
            self.assertEqual(snapshot.recordings[0].usernames, ("Ramesh",))
            self.assertEqual(len(snapshot.profiles), 1)
            self.assertEqual(snapshot.profiles[0].username, "Ramesh")
            self.assertEqual(snapshot.profiles[0].display_name, "Ramesh")
            self.assertTrue(snapshot.profiles[0].playing)


if __name__ == "__main__":
    unittest.main()
