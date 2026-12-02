import sys
from getpass import getpass

from pydantic import TypeAdapter, ValidationError

from app.dependencies.database import get_database_manager
from app.exceptions import EmailAlreadyExistsError
from app.schemas.user import EmailField, NameField, PasswordField
from app.services.user import UserService

_email_adapter: TypeAdapter[str] = TypeAdapter(EmailField)
_name_adapter: TypeAdapter[str | None] = TypeAdapter(NameField)
_password_adapter: TypeAdapter[str] = TypeAdapter(PasswordField)


def main() -> None:
    try:
        email = _email_adapter.validate_python(input("Email: ").strip())
        password = _password_adapter.validate_python(getpass("Password: "))
        if getpass("Confirm password: ") != password:
            print("Error: Passwords do not match", file=sys.stderr)
            raise SystemExit(1)
        full_name = _name_adapter.validate_python(input("Full name (optional): "))
    except ValidationError as error:
        first_message = error.errors()[0]["msg"]
        print(f"Invalid input: {first_message}", file=sys.stderr)
        raise SystemExit(1) from None

    manager = get_database_manager()
    try:
        service = UserService(manager=manager)
        user = service.create_user(
            email=str(email),
            full_name=full_name,
            password=password,
            is_active=True,
            is_superuser=True,
        )
    except EmailAlreadyExistsError as error:
        print(f"Error: {error.code.default_message}", file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        manager.dispose()

    print(f"Created superuser: {user.id}")


if __name__ == "__main__":
    main()
