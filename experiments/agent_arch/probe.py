from concurrent.futures import ThreadPoolExecutor

from gateway import ThinkingClient, MinimalLLMClient, cfg, replace


def test(pair):
    m, on = pair
    c = (ThinkingClient if on else MinimalLLMClient)(
        replace(cfg, model=m, timeout_sec=40)
    )
    try:
        r = c.chat(
            system_prompt="只输出答案。",
            user_prompt="计算37乘以43加上17，输出JSON对象，键为n。",
            max_tokens=1024,
            json_mode=True,
            disable_thinking=not on,
        )
        print(
            m,
            on,
            r.metrics.reasoning_tokens,
            bool(r.raw["choices"][0]["message"].get("reasoning_content")),
            bool(r.content),
            flush=True,
        )
    except Exception as e:
        print(m, on, type(e).__name__, str(e) if isinstance(e, RuntimeError) else "")


if __name__ == "__main__":
    with ThreadPoolExecutor(6) as pool:
        list(
            pool.map(
                test,
                [
                    (m, t)
                    for m in ("deepseek-flash", "deepseek-v4-pro", "qwen4-max")
                    for t in (True, False)
                ],
            )
        )
