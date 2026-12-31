# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Properties of the real workload startup script's environment translation."""

import subprocess
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

_START_SCRIPT = Path(__file__).resolve().parents[3] / "mattermost_rock" / "start.sh"


def _startup_environment(**settings):
    # Intercept only the final exec, without modifying the script or launching Mattermost.
    result = subprocess.run(
        ["bash", "-c", 'exec() { env -0; }; source "$1"', "bash", str(_START_SCRIPT)],
        env={"PATH": "/usr/bin:/bin", **settings},
        check=True,
        capture_output=True,
    )
    return dict(entry.split("=", 1) for entry in result.stdout.decode().split("\0") if entry)


@settings(deadline=None)  # Process startup time is not part of the property.
@given(
    size=st.integers(min_value=0, max_value=1000000),
    debug=st.booleans(),
    image_proxy=st.booleans(),
    custom_emoji=st.booleans(),
)
def test_charm_options_are_translated_to_mattermost(size, debug, image_proxy, custom_emoji):
    """Check that charm options retain their meaning in the workload.

    property: Charm upload limits and booleans retain their meaning in workload settings.
        Generate nonnegative sizes up to one million MB and independent boolean options.
    arrange: Synthetic APP_* values in the Python-style form emitted by paas-charm.
    act: Run the startup script with its final workload exec intercepted.
    assert: Megabytes are converted to bytes and booleans to Mattermost's lowercase form.
    """
    env = _startup_environment(
        APP_MAX_FILE_SIZE=str(size),
        APP_DEBUG=str(debug),
        APP_IMAGE_PROXY_ENABLED=str(image_proxy),
        APP_ENABLE_CUSTOM_EMOJI=str(custom_emoji),
    )
    assert int(env["MM_FILESETTINGS_MAXFILESIZE"]) == size * 1048576
    assert env["MM_LOGSETTINGS_CONSOLELEVEL"] == ("DEBUG" if debug else "INFO")
    assert env["MM_IMAGEPROXYSETTINGS_ENABLE"] == str(image_proxy).lower()
    assert env["MM_SERVICESETTINGS_ENABLECUSTOMEMOJI"] == str(custom_emoji).lower()


@settings(deadline=None)  # Process startup time is not part of the property.
@given(
    port=st.integers(min_value=1, max_value=65535),
    skip_verify=st.booleans(),
    security=st.sampled_from(["none", "tls", "starttls"]),
    auth=st.sampled_from(["none", "plain"]),
)
def test_smtp_relation_settings_survive_startup(port, skip_verify, security, auth):
    """Check that SMTP relation settings retain their meaning in the workload.

    property: SMTP connection and security settings survive the startup conversion.
        Generate valid ports and the SMTP library's transport/auth choices and bool values.
    arrange: Synthetic SMTP_* values as supplied by paas-charm for an active relation.
    act: Run the real startup script without starting the workload.
    assert: The host, port, TLS mode, verification and authentication match the relation.
    """
    env = _startup_environment(
        SMTP_HOST="mail.example.test",
        SMTP_PORT=str(port),
        SMTP_SKIP_SSL_VERIFY=str(skip_verify),
        SMTP_TRANSPORT_SECURITY=security,
        SMTP_AUTH_TYPE=auth,
    )
    assert env["MM_EMAILSETTINGS_SMTPSERVER"] == "mail.example.test"
    assert env["MM_EMAILSETTINGS_SMTPPORT"] == str(port)
    assert (
        env["MM_EMAILSETTINGS_CONNECTIONSECURITY"]
        == {"none": "", "tls": "TLS", "starttls": "STARTTLS"}[security]
    )
    assert env["MM_EMAILSETTINGS_SKIPHOSTVERIFICATION"] == str(skip_verify).lower()
    assert env["MM_EMAILSETTINGS_ENABLESMTPAUTH"] == str(auth == "plain").lower()
