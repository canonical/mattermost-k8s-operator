# Copyright 2026 Canonical Ltd.
# See LICENSE file for licensing details.

"""Properties of the grant-admin-role action."""

import ops.testing
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from charm import MattermostK8sCharm
from tests.unit.test_actions import CHARM_ACTIONS, CHARM_CONFIG, CHARM_META


@settings(max_examples=20, deadline=None)
@given(
    user=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=1, max_size=20),
    success=st.booleans(),
)
def test_admin_action_always_disables_local_mode(user, success):
    """Check cleanup after successful and failed admin commands.

    property: A completed or failed admin command leaves local mode disabled.
        Generate synthetic user names and both command outcomes. Twenty examples bound
        Scenario costs; the deadline is disabled because timing is not the property.
    arrange: Fresh Scenario state with a ready socket and a controlled mmctl result.
    act: Run the grant-admin-role action.
    assert: Success returns the command output; failure reports an error; both disable
        local mode after the command.
    """
    context = ops.testing.Context(
        charm_type=MattermostK8sCharm, meta=CHARM_META, actions=CHARM_ACTIONS, config=CHARM_CONFIG
    )
    container = ops.testing.Container(
        name="app",
        can_connect=True,
        execs=[
            ops.testing.Exec(command_prefix=["/app/bin/mmctl", "--local", "system", "status"]),
            ops.testing.Exec(
                command_prefix=["/app/bin/mmctl", "--local", "roles", "system-admin", user],
                return_code=0 if success else 1,
                stdout="ok",
                stderr="failed",
            ),
        ],
    )
    state = ops.testing.State(containers=[container])
    event = context.on.action("grant-admin-role", params={"user": user})
    if success:
        result = context.run(event, state)
        assert context.action_results["output"] == "ok"
    else:
        with pytest.raises(ops.testing.ActionFailed) as failure:
            context.run(event, state)
        assert "failed" in failure.value.message
        result = failure.value.state
    assert (
        result.get_container("app")
        .plan.services["go"]
        .environment["MM_SERVICESETTINGS_ENABLELOCALMODE"]
        == "false"
    )
