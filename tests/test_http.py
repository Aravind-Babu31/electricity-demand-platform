from demand_platform.http import make_session


def test_retries_are_short_even_if_the_server_asks_for_a_long_wait():
    retry = make_session().get_adapter("https://example.com").max_retries
    assert retry.respect_retry_after_header is False
    assert retry.total == 4
