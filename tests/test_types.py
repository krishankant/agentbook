from kestrel.types import Usage


def test_usage_adds():
    total = Usage(1, 2) + Usage(3, 4)
    assert total == Usage(4, 6)
    assert total.total == 10
