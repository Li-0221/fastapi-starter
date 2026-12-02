import secrets
from collections.abc import Iterator
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.exceptions import EmailAlreadyExistsError
from app.scripts import create_superuser

type CreateUserCall = tuple[str, str | None, str, bool, bool]


class ManagerStub:
    def __init__(self) -> None:
        self.disposed = False

    def dispose(self) -> None:
        self.disposed = True


def test_main_creates_active_superuser(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    password = secrets.token_urlsafe(24)
    user_id = uuid4()
    expected_manager = ManagerStub()
    answers: Iterator[str] = iter(["  admin@example.com  ", "  Admin User  "])
    captured_call: CreateUserCall | None = None

    class UserServiceStub:
        def __init__(self, *, manager: object) -> None:
            assert manager is expected_manager

        def create_user(
            self,
            *,
            email: str,
            full_name: str | None,
            password: str,
            is_active: bool,
            is_superuser: bool,
        ) -> SimpleNamespace:
            nonlocal captured_call
            captured_call = (email, full_name, password, is_active, is_superuser)
            return SimpleNamespace(id=user_id)

    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(create_superuser, "getpass", lambda prompt: password)
    monkeypatch.setattr(create_superuser, "get_database_manager", lambda: expected_manager)
    monkeypatch.setattr(create_superuser, "UserService", UserServiceStub)

    create_superuser.main()

    assert captured_call == (
        "admin@example.com",
        "Admin User",
        password,
        True,
        True,
    )
    assert expected_manager.disposed is True
    assert capsys.readouterr().out == f"Created superuser: {user_id}\n"


def test_main_rejects_invalid_email_before_creating_user(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt: "not-an-email")
    monkeypatch.setattr(
        create_superuser,
        "get_database_manager",
        lambda: pytest.fail("database manager should not be created on invalid email"),
    )

    with pytest.raises(SystemExit) as exit_info:
        create_superuser.main()

    assert exit_info.value.code == 1
    assert "Invalid input:" in capsys.readouterr().err


def test_main_rejects_mismatched_password(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    passwords = iter([secrets.token_urlsafe(16), secrets.token_urlsafe(16)])
    monkeypatch.setattr("builtins.input", lambda prompt: "admin@example.com")
    monkeypatch.setattr(create_superuser, "getpass", lambda prompt: next(passwords))
    monkeypatch.setattr(
        create_superuser,
        "get_database_manager",
        lambda: pytest.fail("database manager should not be created when passwords differ"),
    )

    with pytest.raises(SystemExit) as exit_info:
        create_superuser.main()

    assert exit_info.value.code == 1
    assert "Passwords do not match" in capsys.readouterr().err


def test_main_handles_duplicate_email_and_disposes_manager(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    password = secrets.token_urlsafe(24)
    manager = ManagerStub()
    answers: Iterator[str] = iter(["admin@example.com", "   "])

    class DuplicateUserServiceStub:
        def __init__(self, *, manager: object) -> None:
            del manager

        def create_user(
            self,
            *,
            email: str,
            full_name: str | None,
            password: str,
            is_active: bool,
            is_superuser: bool,
        ) -> SimpleNamespace:
            assert full_name is None
            del email, password, is_active, is_superuser
            raise EmailAlreadyExistsError

    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(create_superuser, "getpass", lambda prompt: password)
    monkeypatch.setattr(create_superuser, "get_database_manager", lambda: manager)
    monkeypatch.setattr(create_superuser, "UserService", DuplicateUserServiceStub)

    with pytest.raises(SystemExit) as exit_info:
        create_superuser.main()

    assert exit_info.value.code == 1
    assert manager.disposed is True
    assert "A user with this email already exists" in capsys.readouterr().err
