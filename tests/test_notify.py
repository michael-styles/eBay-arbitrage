from unittest import mock

from arbitrage import notify
from arbitrage.valuation import Deal


def deal(i, profit, risk=""):
    return Deal(str(i), f"Item {i}", f"https://ebay.com/itm/{i}", "", 50, 150, 20, 10, profit, 0.4,
                1, 20, "active", 0.1, "s", 99.0, risk=risk)


def test_pushes_best_deals_and_summarises_rest():
    with mock.patch.object(notify.requests, "post", return_value=mock.Mock(ok=True)) as post:
        sent = notify.send_ntfy([deal(i, 10 * i) for i in range(8)], topic="t")
    assert sent == 6  # 5 deals + 1 "more" summary
    first = post.call_args_list[0]
    assert first.args[0] == "https://ntfy.sh/t"
    assert first.kwargs["headers"]["Click"] == "https://ebay.com/itm/7"


def test_no_topic_no_push():
    with mock.patch.object(notify.requests, "post") as post:
        assert notify.send_ntfy([deal(1, 50)], topic="") == 0
    post.assert_not_called()
