from auth import ForwardedUser, parse_forwarded_user


def test_parse_forwarded_user_extracts_all_fields():
    headers = {
        "X-authentik-name": "Willem-Jan Spaans",
        "X-authentik-username": "willemjan",
        "X-authentik-email": "willemjan@labzand.com",
    }
    user = parse_forwarded_user(headers)
    assert user == ForwardedUser(
        name="Willem-Jan Spaans",
        username="willemjan",
        email="willemjan@labzand.com",
    )
    assert user.display_name == "Willem-Jan Spaans"


def test_parse_forwarded_user_is_case_insensitive_and_strips():
    headers = {
        "x-authentik-username": "  willemjan  ",
        "X-AUTHENTIK-EMAIL": " willemjan@labzand.com ",
    }
    user = parse_forwarded_user(headers)
    assert user == ForwardedUser(name="", username="willemjan", email="willemjan@labzand.com")
    assert user.display_name == "willemjan"


def test_parse_forwarded_user_falls_back_to_email():
    user = parse_forwarded_user({"X-Authentik-Email": "willemjan@labzand.com"})
    assert user is not None
    assert user.display_name == "willemjan@labzand.com"


def test_parse_forwarded_user_returns_none_when_headers_absent_or_blank():
    assert parse_forwarded_user({}) is None
    assert parse_forwarded_user({"X-authentik-name": "   "}) is None
