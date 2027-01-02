from threading import Event
from mogents.live_meme_probe import LiveMemeSuggestProbe


def test_slow_dns_preserves_other_provider_and_does_not_cache_partial(monkeypatch):
    probe = LiveMemeSuggestProbe(timeout_sec=.15)
    release = Event()
    def stalled(text):
        release.wait(3)
        return ['迟到的结果']
    monkeypatch.setattr(probe, '_fetch_bilibili', stalled)
    monkeypatch.setattr(probe, '_fetch_baidu', lambda text: ['测试名'])
    try:
        first = probe.probe('测试名')
        assert first.baidu_tags == ['测试名'] and not first.bilibili_tags
        assert first.latency_ms < 1200
    finally:
        release.set()
    monkeypatch.setattr(probe, '_fetch_bilibili', lambda text: ['正常结果'])
    assert probe.probe('测试名').bilibili_tags == ['正常结果']
