import re

from ttl_windows_agent.activation import _new_user_code


def test_activation_code_uses_unambiguous_ten_character_alphabet():
    codes = {_new_user_code() for _ in range(100)}
    assert len(codes) > 90
    assert all(re.fullmatch(r"[A-HJ-NP-Z2-9]{10}", code) for code in codes)
