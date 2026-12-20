from routers.onboarding import _mask, own_record_view


def test_mask_shows_only_last_four():
    assert _mask("123456789012") == "••••••••9012" and _mask("") == "" and _mask("12") == "12"


def test_own_record_view_is_shaped_like_a_submission_and_never_carries_pay():
    emp = {"employee_code": "14271", "first_name": "Jagdish", "last_name": "Sain", "designation": "Manager", "department": "Retail", "location": "Mumbai",
           "date_of_joining": "2023-01-15", "phone": "9999999999", "email": "j@x.com", "standard_hours_per_day": 8.5, "basic": 50000}
    prof = {"date_of_birth": "1990-01-01", "aadhar_no": "123456789012", "pan_no": "ABCDE1234F", "bank_account_no": "000111222333",
            "current_address": "Flat 1, Mumbai", "permanent_address": "Village, UP", "reporting_to": "typed name", "confirmation_date": "2023-04-15"}
    v = own_record_view(emp, prof, "Nehal Shah")
    assert v["full_name"] == "Jagdish Sain" and v["reporting_manager"] == "Nehal Shah" and v["shift_hours"] == "8.5 hours a day"
    assert v["aadhar_no"].endswith("9012") and "1234567" not in v["aadhar_no"] and v["pan_no"].endswith("234F")
    assert v["bank_account_no"] == "••••••••2333" and v["source"] == "employee_record" and v["submitted_at"] is None
    assert not any(k in v for k in ("basic", "hra", "password_hash", "salary"))
    assert own_record_view({"first_name": "A"}, {}, "")["reporting_manager"] == ""
