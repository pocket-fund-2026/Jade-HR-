import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from biometric_sync import _apply_aliases  # noqa: E402


def test_alias_only_on_mumbai_store_devices():
    rows = [
        {"EmployeeCode": "201", "SerialNumber": "C26458A457301731"},
        {"EmployeeCode": "201", "SerialNumber": "C2696422DF0E2832"},
        {"EmployeeCode": "14014", "SerialNumber": "C26458A457301731"},
    ]
    assert [r["EmployeeCode"] for r in _apply_aliases(rows)] == ["20001", "201", "14014"]
    assert rows[0]["EmployeeCode"] == "201"
