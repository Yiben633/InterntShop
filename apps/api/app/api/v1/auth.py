"""Validated request contracts for authentication endpoints."""

from pydantic import BaseModel, ConfigDict, EmailStr, SecretStr, field_validator


class RegistrationRequest(BaseModel):
    """Registration input validated before account creation or password hashing."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: SecretStr

    @field_validator("password")
    @classmethod
    def reject_blank_password(cls, value: SecretStr) -> SecretStr:
        """Reject empty and whitespace-only input without changing a valid secret."""
        if not value.get_secret_value().strip():
            raise ValueError("Password must contain a non-whitespace character.")
        return value
