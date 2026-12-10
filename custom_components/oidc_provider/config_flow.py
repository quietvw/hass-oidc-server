"""Config flow for OIDC Provider integration."""

import smtplib

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_ALLOW_CLIENT_METADATA_DOCUMENTS,
    CONF_ALLOW_DYNAMIC_REGISTRATION,
    CONF_EMAIL_SENDER,
    CONF_EMAIL_SMTP_HOST,
    CONF_EMAIL_SMTP_PASSWORD,
    CONF_EMAIL_SMTP_PORT,
    CONF_EMAIL_SMTP_SECURITY,
    CONF_EMAIL_SMTP_TEST,
    CONF_EMAIL_SMTP_USERNAME,
    CONF_REQUIRE_MFA_FOR_SSO,
    CONF_REQUIRE_PKCE,
    DEFAULT_ALLOW_CLIENT_METADATA_DOCUMENTS,
    DEFAULT_ALLOW_DYNAMIC_REGISTRATION,
    DEFAULT_EMAIL_SENDER,
    DEFAULT_EMAIL_SMTP_HOST,
    DEFAULT_EMAIL_SMTP_PASSWORD,
    DEFAULT_EMAIL_SMTP_PORT,
    DEFAULT_EMAIL_SMTP_SECURITY,
    DEFAULT_EMAIL_SMTP_TEST,
    DEFAULT_EMAIL_SMTP_USERNAME,
    DEFAULT_REQUIRE_MFA_FOR_SSO,
    DEFAULT_REQUIRE_PKCE,
    DOMAIN,
    PANEL_CLIENTS_PATH,
    PANEL_EMAIL_PATH,
    PANEL_SESSIONS_PATH,
)
from .email_manager import send_test_email


class OIDCProviderConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for OIDC Provider."""

    VERSION = 1
    # Entries from minor version 3 on record the dynamic registration and client
    # metadata document choices in their options; async_migrate_entry brings
    # older entries up to it.
    MINOR_VERSION = 3

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        if user_input is not None:
            return self.async_create_entry(
                title="OIDC Provider",
                data={},
                options={
                    CONF_ALLOW_CLIENT_METADATA_DOCUMENTS: user_input.get(
                        CONF_ALLOW_CLIENT_METADATA_DOCUMENTS,
                        DEFAULT_ALLOW_CLIENT_METADATA_DOCUMENTS,
                    ),
                    CONF_ALLOW_DYNAMIC_REGISTRATION: user_input.get(
                        CONF_ALLOW_DYNAMIC_REGISTRATION, DEFAULT_ALLOW_DYNAMIC_REGISTRATION
                    ),
                },
            )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_ALLOW_CLIENT_METADATA_DOCUMENTS,
                        default=DEFAULT_ALLOW_CLIENT_METADATA_DOCUMENTS,
                    ): bool,
                    vol.Optional(
                        CONF_ALLOW_DYNAMIC_REGISTRATION,
                        default=DEFAULT_ALLOW_DYNAMIC_REGISTRATION,
                    ): bool,
                }
            ),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return OIDCProviderOptionsFlow()


class OIDCProviderOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow for OIDC Provider."""

    async def async_step_init(self, user_input=None):
        """Manage the options."""
        if user_input is not None:
            options = dict(user_input)
            send_test = options.pop(CONF_EMAIL_SMTP_TEST, False)
            if not options.get(CONF_EMAIL_SMTP_PASSWORD):
                if password := self.config_entry.options.get(CONF_EMAIL_SMTP_PASSWORD):
                    options[CONF_EMAIL_SMTP_PASSWORD] = password
                else:
                    options.pop(CONF_EMAIL_SMTP_PASSWORD, None)
            if send_test:
                try:
                    await send_test_email(
                        self.hass,
                        {
                            "host": options.get(CONF_EMAIL_SMTP_HOST, DEFAULT_EMAIL_SMTP_HOST),
                            "port": options.get(CONF_EMAIL_SMTP_PORT, DEFAULT_EMAIL_SMTP_PORT),
                            "security": options.get(
                                CONF_EMAIL_SMTP_SECURITY, DEFAULT_EMAIL_SMTP_SECURITY
                            ),
                            "username": options.get(
                                CONF_EMAIL_SMTP_USERNAME, DEFAULT_EMAIL_SMTP_USERNAME
                            ),
                            "password": options.get(
                                CONF_EMAIL_SMTP_PASSWORD, DEFAULT_EMAIL_SMTP_PASSWORD
                            ),
                            "sender": options.get(CONF_EMAIL_SENDER, DEFAULT_EMAIL_SENDER),
                        },
                    )
                except (OSError, smtplib.SMTPException, ValueError):
                    return self.async_show_form(
                        step_id="init",
                        data_schema=self._options_schema(user_input),
                        errors={"base": "cannot_send_test_email"},
                    )
            return self.async_create_entry(title="", data=options)

        options = self.config_entry.options or {}

        return self.async_show_form(
            step_id="init",
            description_placeholders={
                "clients_url": PANEL_CLIENTS_PATH,
                "sessions_url": PANEL_SESSIONS_PATH,
                "email_url": PANEL_EMAIL_PATH,
            },
            data_schema=self._options_schema(options),
        )

    def _options_schema(self, options):
        """Return the options form schema using the given values as defaults."""
        return vol.Schema(
            {
                vol.Optional(
                    CONF_REQUIRE_PKCE,
                    default=options.get(CONF_REQUIRE_PKCE, DEFAULT_REQUIRE_PKCE),
                ): bool,
                vol.Optional(
                    CONF_REQUIRE_MFA_FOR_SSO,
                    default=options.get(
                        CONF_REQUIRE_MFA_FOR_SSO, DEFAULT_REQUIRE_MFA_FOR_SSO
                    ),
                ): bool,
                vol.Optional(
                    CONF_ALLOW_CLIENT_METADATA_DOCUMENTS,
                    default=options.get(
                        CONF_ALLOW_CLIENT_METADATA_DOCUMENTS,
                        DEFAULT_ALLOW_CLIENT_METADATA_DOCUMENTS,
                    ),
                ): bool,
                vol.Optional(
                    CONF_ALLOW_DYNAMIC_REGISTRATION,
                    default=options.get(
                        CONF_ALLOW_DYNAMIC_REGISTRATION, DEFAULT_ALLOW_DYNAMIC_REGISTRATION
                    ),
                ): bool,
                vol.Optional(
                    CONF_EMAIL_SMTP_HOST,
                    default=options.get(CONF_EMAIL_SMTP_HOST, DEFAULT_EMAIL_SMTP_HOST),
                ): str,
                vol.Optional(
                    CONF_EMAIL_SMTP_PORT,
                    default=options.get(CONF_EMAIL_SMTP_PORT, DEFAULT_EMAIL_SMTP_PORT),
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
                vol.Optional(
                    CONF_EMAIL_SMTP_SECURITY,
                    default=options.get(CONF_EMAIL_SMTP_SECURITY, DEFAULT_EMAIL_SMTP_SECURITY),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=["tls", "starttls", "none"],
                        translation_key=CONF_EMAIL_SMTP_SECURITY,
                    )
                ),
                vol.Optional(
                    CONF_EMAIL_SMTP_USERNAME,
                    default=options.get(CONF_EMAIL_SMTP_USERNAME, DEFAULT_EMAIL_SMTP_USERNAME),
                ): str,
                vol.Optional(
                    CONF_EMAIL_SMTP_PASSWORD,
                    default=DEFAULT_EMAIL_SMTP_PASSWORD,
                ): TextSelector(
                    TextSelectorConfig(
                        type=TextSelectorType.PASSWORD,
                        autocomplete="new-password",
                    )
                ),
                vol.Optional(
                    CONF_EMAIL_SENDER,
                    default=options.get(CONF_EMAIL_SENDER, DEFAULT_EMAIL_SENDER),
                ): str,
                vol.Optional(
                    CONF_EMAIL_SMTP_TEST,
                    default=DEFAULT_EMAIL_SMTP_TEST,
                ): bool,
            }
        )
