from typing import Literal
import re
import unicodedata

from email_validator import EmailNotValidError, validate_email
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Email(Input):
    email: str = Field(max_length=191)

    @field_validator("email")
    @classmethod
    def email_address(cls, value):
        try:
            normalized = validate_email(value.strip(), check_deliverability=False,
                                        test_environment=True, allow_smtputf8=False).ascii_email
        except EmailNotValidError:
            raise ValueError("Enter a valid email address.") from None
        if not normalized or len(normalized) > 191:
            raise ValueError("Email is too long.")
        return normalized.lower()


class Login(Email):
    password: SecretStr = Field(min_length=1, max_length=128)


class NewPassword(Input):
    password: SecretStr = Field(min_length=12, max_length=128)
    confirm_password: SecretStr

    @model_validator(mode="after")
    def matches(self):
        if self.password != self.confirm_password or not self.password.get_secret_value().strip():
            raise ValueError("Enter matching passwords of at least 12 characters.")
        return self


Gender = Literal["Male","Female","Other","Prefer not to say"]


class Registration(Email, NewPassword):
    gender: Gender | None = None
    first: str = Field(min_length=1, max_length=191)
    last: str = Field(min_length=1, max_length=191)
    mobile: str = Field(max_length=32)
    age: int | None = Field(default=None, ge=1, le=130)
    address: str | None = Field(default=None, max_length=500)

    @field_validator("age", "address", mode="before")
    @classmethod
    def optional(cls, value):
        return None if value == "" else value

    @field_validator("first", "last")
    @classmethod
    def name(cls, value):
        value = unicodedata.normalize("NFC", value.strip())
        if not any(c.isalpha() for c in value) or any(
            unicodedata.category(c)[0] not in "LM" and c not in " .'-’" for c in value
        ):
            raise ValueError("Check the name.")
        return value

    @field_validator("mobile")
    @classmethod
    def phone(cls, value):
        number = re.sub(r"[\s().-]", "", value)
        if re.fullmatch(r"[0-9]{10}", number):
            number = "+91" + number
        if not re.fullmatch(r"\+[1-9][0-9]{7,14}", number):
            raise ValueError("Use ten Indian digits or an international number with +.")
        return number


class Verification(Email):
    token: SecretStr = Field(min_length=6, max_length=6)

    @field_validator("token")
    @classmethod
    def numeric(cls, value):
        if not re.fullmatch("[0-9]{6}", value.get_secret_value()):
            raise ValueError("Enter six digits.")
        return value


class Code(Input):
    token: SecretStr = Field(min_length=32, max_length=128)


class Reset(Code, NewPassword):
    pass
