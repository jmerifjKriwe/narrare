"""The update interval's one source: the kernel constants the backend reads.

The user column's default, the settings schema's bounds and the settings
service's carried-null reset all name the kernel constants instead of their own
literals. The web keeps its mirror and pins it against the committed API
document (``UpdatesSection.contract.test.ts``).
"""

from app.capabilities.settings.schemas import SettingsUpdate
from app.kernel.contracts.user import User
from app.kernel.updates.constants import (
    UPDATE_CHECK_INTERVAL_DEFAULT,
    UPDATE_CHECK_INTERVAL_MAX,
    UPDATE_CHECK_INTERVAL_MIN,
)


def test_the_product_answer_is_stated_once() -> None:
    assert UPDATE_CHECK_INTERVAL_DEFAULT == 7
    assert (UPDATE_CHECK_INTERVAL_MIN, UPDATE_CHECK_INTERVAL_MAX) == (1, 365)


def test_the_user_column_uses_the_kernel_default() -> None:
    column = User.__table__.c.update_check_interval_days
    assert column.default.arg == UPDATE_CHECK_INTERVAL_DEFAULT
    assert column.server_default.arg == str(UPDATE_CHECK_INTERVAL_DEFAULT)


def test_the_settings_schema_uses_the_kernel_bounds_and_states_the_default() -> None:
    schema = SettingsUpdate.model_json_schema()["properties"]["update_check_interval_days"]
    integer = next(entry for entry in schema["anyOf"] if "minimum" in entry)
    assert integer["minimum"] == UPDATE_CHECK_INTERVAL_MIN
    assert integer["maximum"] == UPDATE_CHECK_INTERVAL_MAX
    assert schema["x-narrare-null-reset"] == UPDATE_CHECK_INTERVAL_DEFAULT
