"""Tests for linked email addresses and verification."""

import json
import time
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from custom_components.oidc_provider.const import DOMAIN
from custom_components.oidc_provider.email_manager import (
    email_for_user,
    send_test_email,
    send_verification_email,
    valid_email,
)
from custom_components.oidc_provider.http import (
    OIDCContinueView,
    OIDCEmailView,
    OIDCUserEmailsView,
)


def _hass():
    user = Mock(id="user1", is_admin=False)
    user.credentials = [
        Mock(
            auth_provider_type="homeassistant",
            auth_provider_id=None,
            data={"username": "ha-user"},
        )
    ]
    provider = Mock(async_validate_login=AsyncMock())
    store = Mock(async_save=AsyncMock())
    hass = Mock()
    hass.data = {
        DOMAIN: {
            "emails": {},
            "email_store": store,
            "email_smtp": {"host": "smtp.example.com", "port": 465, "sender": "ha@example.com"},
        }
    }
    hass.auth.get_auth_provider = Mock(return_value=provider)
    hass.auth.async_get_users = AsyncMock(return_value=[user])
    hass.auth.async_get_user = AsyncMock(return_value=user)
    return hass, user, provider, store


def _request(hass, user, body=None, is_admin=None, query=None):
    request = MagicMock()
    request.app = {"hass": hass}
    request.__getitem__.side_effect = lambda key: (
        Mock(
            id=user.id,
            is_admin=user.is_admin if is_admin is None else is_admin,
            credentials=getattr(user, "credentials", []),
        )
        if key == "hass_user"
        else None
    )
    request.query = query or {}
    request.json = AsyncMock(return_value=body)
    return request


async def test_user_verifies_email_with_a_password_and_one_time_code():
    hass, user, provider, store = _hass()
    with (
        patch("custom_components.oidc_provider.http.new_verification_code", return_value="083149"),
        patch(
            "custom_components.oidc_provider.http.send_verification_email",
            new_callable=AsyncMock,
        ),
    ):
        response = await OIDCEmailView().post(
            _request(hass, user, {"email": "person@example.com", "password": "correct horse"})
        )

    assert response.status == 202
    assert json.loads(response.body) == {
        "pending_email": "person@example.com",
        "verification_required": True,
    }
    provider.async_validate_login.assert_awaited_once_with("ha-user", "correct horse")
    assert email_for_user(hass, user.id) is None

    response = await OIDCEmailView().post(_request(hass, user, {"code": "083149"}))

    assert response.status == 200
    assert email_for_user(hass, user.id) == {"email": "person@example.com", "verified": True}
    assert store.async_save.await_count == 2


async def test_email_change_requires_password_and_rejects_bad_codes():
    hass, user, provider, _ = _hass()
    hass.data[DOMAIN]["emails"][user.id] = {
        "email": "old@example.com",
        "verified": True,
        "pending_email": "new@example.com",
        "pending_code_hash": "not-the-code",
        "pending_expires_at": time.time() + 60,
        "code_attempts": 0,
    }
    provider.async_validate_login.side_effect = ValueError("wrong password")

    response = await OIDCEmailView().post(
        _request(hass, user, {"email": "new@example.com", "password": "wrong"})
    )

    assert response.status == 403
    assert email_for_user(hass, user.id)["email"] == "old@example.com"

    response = await OIDCEmailView().post(_request(hass, user, {"code": "111111"}))

    assert response.status == 400
    assert email_for_user(hass, user.id)["email"] == "old@example.com"
    assert hass.data[DOMAIN]["emails"][user.id]["code_attempts"] == 1


async def test_expired_code_cannot_verify_email():
    hass, user, _, _ = _hass()
    hass.data[DOMAIN]["emails"][user.id] = {
        "pending_email": "person@example.com",
        "pending_code_hash": "unused",
        "pending_expires_at": time.time() - 1,
    }

    response = await OIDCEmailView().post(_request(hass, user, {"code": "123456"}))

    assert response.status == 400
    assert email_for_user(hass, user.id) is None


async def test_admin_can_set_and_remove_an_email_but_users_cannot():
    hass, user, _, store = _hass()
    view = OIDCUserEmailsView()

    response = await view.put(
        _request(hass, user, {"user_id": user.id, "email": "person@example.com"}, is_admin=False)
    )

    assert response.status == 403
    assert hass.data[DOMAIN]["emails"] == {}

    response = await view.put(
        _request(hass, user, {"user_id": user.id, "email": "person@example.com"}, is_admin=True)
    )

    assert response.status == 200
    assert email_for_user(hass, user.id)["email"] == "person@example.com"

    response = await view.delete(_request(hass, user, is_admin=True, query={"user_id": user.id}))

    assert response.status == 200
    assert email_for_user(hass, user.id) is None
    assert store.async_save.await_count == 2


def test_email_addresses_are_validated_before_storage_or_sending():
    assert valid_email("person+ha@example.com")
    assert not valid_email("not-an-address")
    assert not valid_email("person@example..com")
    assert not valid_email("person@example.com\nBcc: other@example.com")


async def test_verification_email_supports_each_smtp_security_mode():
    hass, _, _, _ = _hass()
    hass.async_add_executor_job = AsyncMock(side_effect=lambda callback: callback())

    for mode in ("tls", "starttls", "none"):
        smtp = MagicMock()
        smtp.__enter__.return_value = smtp
        hass.data[DOMAIN]["email_smtp"]["security"] = mode
        with (
            patch("custom_components.oidc_provider.email_manager.smtplib.SMTP_SSL") as smtp_ssl,
            patch("custom_components.oidc_provider.email_manager.smtplib.SMTP") as smtp_plain,
        ):
            smtp_ssl.return_value = smtp
            smtp_plain.return_value = smtp
            await send_verification_email(hass, "person@example.com", "123456")

        if mode == "tls":
            smtp_ssl.assert_called_once()
            smtp_plain.assert_not_called()
            smtp.starttls.assert_not_called()
        else:
            smtp_plain.assert_called_once()
            smtp_ssl.assert_not_called()
            if mode == "starttls":
                smtp.starttls.assert_called_once()
            else:
                smtp.starttls.assert_not_called()
        assert smtp.send_message.call_args.args[0]["To"] == "person@example.com"


async def test_test_email_is_sent_to_the_configured_sender():
    hass, _, _, _ = _hass()
    hass.async_add_executor_job = AsyncMock(side_effect=lambda callback: callback())
    smtp = MagicMock()
    smtp.__enter__.return_value = smtp

    with patch(
        "custom_components.oidc_provider.email_manager.smtplib.SMTP_SSL",
        return_value=smtp,
    ):
        await send_test_email(hass)

    message = smtp.send_message.call_args.args[0]
    assert message["From"] == "ha@example.com"
    assert message["To"] == "ha@example.com"
    assert message["Subject"] == "Home Assistant SMTP test"


async def test_oidc_consent_requires_a_verified_email_before_redirect():
    hass, user, _, _ = _hass()
    hass.data[DOMAIN].update(
        clients={"client": {"client_name": "App"}},
        pending_auth_requests={
            "request": {
                "client_id": "client",
                "redirect_uri": "https://app.example.com/callback",
                "scope": "openid email",
                "expires_at": time.time() + 60,
            }
        },
    )
    request = _request(hass, user)
    request.query = {"request_id": "request"}

    response = await OIDCContinueView().get(request)

    assert response.status == 200
    assert json.loads(response.body) == {"email_required": True, "consent_required": True}

    request.json = AsyncMock(return_value={"request_id": "request", "approve": True})

    response = await OIDCContinueView().post(request)

    assert response.status == 403
    assert "authorization_codes" not in hass.data[DOMAIN]
    assert "request" in hass.data[DOMAIN]["pending_auth_requests"]

    request.json = AsyncMock(return_value={"request_id": "request", "approve": False})

    response = await OIDCContinueView().post(request)

    assert response.status == 403
    assert "request" in hass.data[DOMAIN]["pending_auth_requests"]


async def test_verified_email_allows_oidc_consent():
    hass, user, _, _ = _hass()
    hass.data[DOMAIN].update(
        emails={user.id: {"email": "person@example.com", "verified": True}},
        authorization_codes={},
        clients={"client": {"client_name": "App"}},
        pending_auth_requests={
            "request": {
                "client_id": "client",
                "redirect_uri": "https://app.example.com/callback",
                "scope": "openid email",
                "state": "state",
                "code_challenge": "challenge",
                "code_challenge_method": "S256",
                "expires_at": time.time() + 60,
            }
        },
    )
    request = _request(hass, user, {"request_id": "request", "approve": True})
    request.query = {"request_id": "request"}

    response = await OIDCContinueView().get(request)

    assert response.status == 200
    assert json.loads(response.body)["client_name"] == "App"

    response = await OIDCContinueView().post(request)

    assert response.status == 200
    assert json.loads(response.body)["redirect_url"].startswith("https://app.example.com/callback?")
