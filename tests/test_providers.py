from src.modules.response.services.providers import OpenAICompatibleProvider


async def test_openai_compatible_sends_system_and_context_once(httpx_mock_openai):
    prov = OpenAICompatibleProvider("https://x/v1", "k", "m", "Teste", http_client=httpx_mock_openai.client)
    out = [t async for _, t in prov.stream("SYS", "CTX", [{"role": "user", "content": "q"}])]
    sent = httpx_mock_openai.last_request_json
    assert sent["messages"][0] == {"role": "system", "content": "SYS\n\nCTX"} and sent["stream"] is True
    assert sent["messages"][1] == {"role": "user", "content": "q"} and sent["model"] == "m"
    assert "".join(out) == "Olá mundo"
    assert (prov.usage.input_tokens, prov.usage.output_tokens) == (10, 2)


async def test_openai_compatible_marks_cut_answers_incomplete(httpx_mock_openai):
    prov = OpenAICompatibleProvider("https://x/v1", "k", "m", "Teste", http_client=httpx_mock_openai.client)
    [_ async for _ in prov.stream("s", "c", [])]
    assert prov.complete is True
    httpx_mock_openai.finish_reason = "length"
    [_ async for _ in prov.stream("s", "c", [])]
    assert prov.complete is False


async def test_claude_caches_the_ppc_for_5_minutes_not_1_hour():
    """Com pouco movimento, gravar o cache de 1 h (2x o preço) quase nunca compensa; o de 5 min custa 1,25x."""
    from types import SimpleNamespace

    from src.modules.response.services.providers import AnthropicProvider

    sent = {}

    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

        async def get_final_message(self):
            usage = SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0,
                                    cache_creation_input_tokens=0)
            return SimpleNamespace(model="m", usage=usage, stop_reason="end_turn")

    def stream(**kwargs):
        sent.update(kwargs)
        return Stream()

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    [_ async for _ in AnthropicProvider(client, "m", "low", "Gratuito · Claude").stream("s", "PPC", [])]
    ppc_block = sent["system"][1]
    assert ppc_block["text"] == "PPC" and ppc_block["cache_control"] == {"type": "ephemeral"}
