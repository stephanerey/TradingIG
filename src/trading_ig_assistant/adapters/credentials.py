"""Credential value objects and storage abstractions."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from typing import Protocol

from trading_ig_assistant.utils.redaction import REDACTED


@dataclass(frozen=True, repr=False)
class SecretValue:
    """A secret that redacts itself in string and repr output."""

    _value: str

    def __post_init__(self) -> None:
        if not isinstance(self._value, str) or not self._value:
            raise ValueError("Secret values must be non-empty strings.")

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return REDACTED

    def __str__(self) -> str:
        return REDACTED


def _coerce_secret(value: SecretValue | str) -> SecretValue:
    return value if isinstance(value, SecretValue) else SecretValue(value)


@dataclass(frozen=True, repr=False)
class IGCredentials:
    username: str
    password: SecretValue
    api_key: SecretValue

    def __init__(self, username: str, password: SecretValue | str, api_key: SecretValue | str):
        if not username:
            raise ValueError("IG username is required.")
        object.__setattr__(self, "username", username)
        object.__setattr__(self, "password", _coerce_secret(password))
        object.__setattr__(self, "api_key", _coerce_secret(api_key))

    def __repr__(self) -> str:
        return (
            "IGCredentials("
            f"username={self.username!r}, "
            f"password={REDACTED}, "
            f"api_key={REDACTED})"
        )


class CredentialStore(Protocol):
    def load(self, username: str) -> IGCredentials | None:
        """Load credentials for a username."""

    def save(self, credentials: IGCredentials) -> None:
        """Persist credentials."""

    def delete(self, username: str) -> None:
        """Delete credentials for a username."""


class InMemoryCredentialStore:
    """Test-only credential store."""

    def __init__(self) -> None:
        self._credentials: dict[str, IGCredentials] = {}

    def load(self, username: str) -> IGCredentials | None:
        return self._credentials.get(username)

    def save(self, credentials: IGCredentials) -> None:
        self._credentials[credentials.username] = credentials

    def delete(self, username: str) -> None:
        self._credentials.pop(username, None)


class InMemoryApiKeyStore:
    """Test-only provider API-key store."""

    def __init__(self) -> None:
        self._keys: dict[str, SecretValue] = {}

    def get(self, provider_id: str) -> SecretValue | None:
        return self._keys.get(provider_id)

    def set(self, provider_id: str, key: SecretValue) -> None:
        self._keys[provider_id] = key

    def delete(self, provider_id: str) -> None:
        self._keys.pop(provider_id, None)


class KeyringApiKeyStore:
    """Provider API keys stored in the operating-system credential manager."""

    def __init__(
        self,
        service_name: str = "trading-ig-assistant-api-providers",
        *,
        keyring_backend: object | None = None,
    ) -> None:
        if keyring_backend is None:
            try:
                import keyring  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("The secure keyring backend is unavailable.") from exc
            keyring_backend = keyring
        self._keyring = keyring_backend
        self._service_name = service_name

    @staticmethod
    def _entry(provider_id: str) -> str:
        return f"provider:{provider_id}:api-key"

    def get(self, provider_id: str) -> SecretValue | None:
        value = self._keyring.get_password(self._service_name, self._entry(provider_id))
        return SecretValue(value) if value else None

    def set(self, provider_id: str, key: SecretValue) -> None:
        self._keyring.set_password(
            self._service_name,
            self._entry(provider_id),
            key.reveal(),
        )

    def delete(self, provider_id: str) -> None:
        try:
            self._keyring.delete_password(self._service_name, self._entry(provider_id))
        except Exception:
            return


class KeyringCredentialStore:
    """OS keyring-backed credential store.

    This adapter imports keyring lazily so the base package remains dependency-light.
    """

    def __init__(
        self,
        service_name: str = "trading-ig-assistant",
        *,
        keyring_backend: object | None = None,
    ) -> None:
        if keyring_backend is None:
            try:
                import keyring  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("The secure keyring backend is unavailable.") from exc
            keyring_backend = keyring
        self._keyring = keyring_backend
        self._service_name = service_name

    def load(self, username: str) -> IGCredentials | None:
        password = self._keyring.get_password(self._service_name, f"{username}:password")
        api_key = self._keyring.get_password(self._service_name, f"{username}:api_key")
        if not password or not api_key:
            return None
        return IGCredentials(username=username, password=password, api_key=api_key)

    def load_profile(self, profile_key: str, username: str) -> IGCredentials | None:
        entry = self._profile_entry(profile_key)
        try:
            record = self._keyring.get_password(self._service_name, entry)
            if record is not None:
                payload = json.loads(record)
                return IGCredentials(
                    username=payload["identifier"],
                    password=payload["password"],
                    api_key=payload["api_key"],
                )
            # Only the historical pair tagged with this environment is eligible.
            if username:
                password = self._keyring.get_password(
                    self._service_name, f"{profile_key}:password"
                )
                api_key = self._keyring.get_password(self._service_name, f"{profile_key}:api_key")
                if password and api_key:
                    return IGCredentials(username=username, password=password, api_key=api_key)
            return None
        except Exception:
            raise RuntimeError("Unable to read the IG profile from the secure store.") from None

    def save(self, credentials: IGCredentials) -> None:
        self._keyring.set_password(
            self._service_name,
            f"{credentials.username}:password",
            credentials.password.reveal(),
        )
        self._keyring.set_password(
            self._service_name,
            f"{credentials.username}:api_key",
            credentials.api_key.reveal(),
        )

    def save_profile(self, profile_key: str, credentials: IGCredentials) -> None:
        entry = self._profile_entry(profile_key)
        try:
            self._keyring.set_password(
                self._service_name,
                entry,
                json.dumps(
                    {
                        "identifier": credentials.username,
                        "password": credentials.password.reveal(),
                        "api_key": credentials.api_key.reveal(),
                    },
                    ensure_ascii=False,
                ),
            )
        except Exception:
            raise RuntimeError("Unable to save the IG profile in the secure store.") from None

    def delete_profile(self, profile_key: str) -> None:
        entry = self._profile_entry(profile_key)
        try:
            # Remove historical scoped entries before the preferred record so a
            # partially failed deletion cannot reactivate an old credential pair.
            for key in (f"{profile_key}:password", f"{profile_key}:api_key", entry):
                if self._keyring.get_password(self._service_name, key) is not None:
                    self._keyring.delete_password(self._service_name, key)
        except Exception:
            raise RuntimeError("Unable to delete the IG profile from the secure store.") from None

    @staticmethod
    def _profile_entry(profile_key: str) -> str:
        if profile_key not in {"demo", "live"}:
            raise ValueError("An explicit IG profile environment is required.")
        return f"ig-profile:v2:{profile_key}"

    def delete(self, username: str) -> None:
        for suffix in ("password", "api_key"):
            try:
                self._keyring.delete_password(self._service_name, f"{username}:{suffix}")
            except Exception:
                # Keyring backends raise different exceptions for missing entries.
                continue


class WindowsCredentialStore:
    """Windows Credential Manager fallback using built-in system tools."""

    def __init__(self, service_name: str = "trading-ig-assistant") -> None:
        self._service_name = service_name

    def load(self, username: str) -> IGCredentials | None:
        password = self._read_secret(f"{username}:password")
        api_key = self._read_secret(f"{username}:api_key")
        if not password or not api_key:
            return None
        return IGCredentials(username=username, password=password, api_key=api_key)

    def save(self, credentials: IGCredentials) -> None:
        self._write_secret(f"{credentials.username}:password", credentials.password.reveal())
        self._write_secret(f"{credentials.username}:api_key", credentials.api_key.reveal())

    def load_profile(self, profile_key: str, username: str) -> IGCredentials | None:
        password = self._read_secret(f"{profile_key}:password")
        api_key = self._read_secret(f"{profile_key}:api_key")
        if not password or not api_key:
            return None
        return IGCredentials(username=username, password=password, api_key=api_key)

    def save_profile(self, profile_key: str, credentials: IGCredentials) -> None:
        for key in {profile_key, credentials.username}:
            self._write_secret(f"{key}:password", credentials.password.reveal())
            self._write_secret(f"{key}:api_key", credentials.api_key.reveal())

    def delete(self, username: str) -> None:
        self._delete_secret(f"{username}:password")
        self._delete_secret(f"{username}:api_key")

    def _target(self, key: str) -> str:
        return f"{self._service_name}:{key}"

    def _write_secret(self, key: str, secret: str) -> None:
        subprocess.run(
            [
                "cmdkey.exe",
                f"/generic:{self._target(key)}",
                "/user:TradingIG",
                f"/pass:{secret}",
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    def _read_secret(self, key: str) -> str | None:
        target = self._target(key)
        script = (
            "$signature = @'\n"
            "using System;\n"
            "using System.Runtime.InteropServices;\n"
            "public static class CredMan {\n"
            "  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]\n"
            "  public struct CREDENTIAL {\n"
            "    public UInt32 Flags;\n"
            "    public UInt32 Type;\n"
            "    public string TargetName;\n"
            "    public string Comment;\n"
            "    public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;\n"
            "    public UInt32 CredentialBlobSize;\n"
            "    public IntPtr CredentialBlob;\n"
            "    public UInt32 Persist;\n"
            "    public UInt32 AttributeCount;\n"
            "    public IntPtr Attributes;\n"
            "    public string TargetAlias;\n"
            "    public string UserName;\n"
            "  }\n"
            "  [DllImport(\"advapi32.dll\", SetLastError=true, CharSet=CharSet.Unicode)]\n"
            "  public static extern bool CredRead(string target, int type, int reservedFlag, "
            "out IntPtr credentialPtr);\n"
            "  [DllImport(\"advapi32.dll\", SetLastError=true)]\n"
            "  public static extern void CredFree(IntPtr buffer);\n"
            "}\n"
            "'@\n"
            "Add-Type $signature -ErrorAction SilentlyContinue\n"
            "$ptr = [IntPtr]::Zero\n"
            f"$ok = [CredMan]::CredRead('{target}', 1, 0, [ref]$ptr)\n"
            "if (-not $ok) { exit 0 }\n"
            "$cred = [Runtime.InteropServices.Marshal]::PtrToStructure($ptr, "
            "[type][CredMan+CREDENTIAL])\n"
            "$secret = [Runtime.InteropServices.Marshal]::PtrToStringUni("
            "$cred.CredentialBlob, [int]($cred.CredentialBlobSize / 2))\n"
            "[CredMan]::CredFree($ptr)\n"
            "Write-Output $secret\n"
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            check=False,
            capture_output=True,
            text=True,
        )
        secret = result.stdout.strip()
        return secret or None

    def _delete_secret(self, key: str) -> None:
        subprocess.run(
            ["cmdkey.exe", f"/delete:{self._target(key)}"],
            check=False,
            capture_output=True,
            text=True,
        )


def build_default_credential_store() -> object | None:
    try:
        return KeyringCredentialStore()
    except RuntimeError:
        pass

    try:
        subprocess.run(
            ["cmdkey.exe", "/list"],
            check=True,
            capture_output=True,
            text=True,
        )
    except Exception:
        return None
    return WindowsCredentialStore()
