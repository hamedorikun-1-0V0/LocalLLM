"""CPU-only check for overlapping TabbyAPI long/short encodes and cache hits."""
import argparse
import asyncio
import hashlib
import inspect
import json
import os
import sys
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path, help="Local tokenizer directory")
    parser.add_argument("--tabby", required=True, type=Path, help="TabbyAPI source root")
    parser.add_argument("--engine", type=Path, help="Optional ExLlamaV3 source root or isolated installation")
    parser.add_argument("--rounds", type=int, default=12)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", CUDA_VISIBLE_DEVICES="")
    os.environ.setdefault("RAYON_NUM_THREADS", "4")
    sys.path.insert(0, str(args.tabby.resolve()))
    if args.engine:
        sys.path.insert(0, str(args.engine.resolve()))

    from backends.exllamav3.model import ExllamaV3Container
    from common import model
    from endpoints.core import router
    from endpoints.core.types.token import TokenEncodeRequest
    from tokenizers import Tokenizer as HF

    from exllamav3 import Tokenizer

    path = Path(inspect.getfile(Tokenizer)).resolve()
    if args.engine:
        assert path.is_relative_to(args.engine.resolve()), path
    assert Path(inspect.getfile(ExllamaV3Container)).resolve().is_relative_to(args.tabby.resolve())
    tok = Tokenizer(SimpleNamespace(
        directory=str(args.model.resolve()), pad_token_id=None,
        bos_token_id=None, eos_token_id=None, eos_token_id_list=[],
    ))
    ref = HF.from_file(str(args.model / "tokenizer.json"))
    ref.no_padding()
    ref.no_truncation()
    # Only this isolated, model-free instance participates in the check.
    c = ExllamaV3Container.__new__(ExllamaV3Container)
    c.tokenizer = tok
    c.hf_model = SimpleNamespace(add_bos_token=lambda: False)
    c.encode_cache = OrderedDict()

    def expected(text, special):
        ref.encode_special_tokens = not special
        return ref.encode(text, add_special_tokens=False).ids

    def encode(text, special):
        return tok.encode(text, encode_special_tokens=special)[0].tolist()

    prompts = [
        "".join(f"<|im_start|>user\nQuestion {i} about the weather and the forecast.<|im_end|>\n"
                "<|im_start|>assistant\nYes.<|im_end|>\n" for i in range(1100)),
        "<|im_start|>user\n" + "".join(
            f"def get_cost_{i}(x):\n    return (x + {i}) * {i % 16 or 2}\n" for i in range(1450)
        ) + "<|im_end|>\n<|im_start|>assistant\n",
        "a <|im_start|> z" * 4000,
        ("N 123 4 <|im_end|> math.\r\n" + "\u4e2d\u6587\u95ee\u7b54\uff0c\u8bd5\u8bd5\u957f\u6587\u672c\u3002") * 1880,
    ]
    results = dict(long=0, short=0, tabby_repeats=0, engine_repeats=0, extended=0)
    lengths = []

    def clear():
        c.encode_cache.clear()
        if hasattr(tok, "chunk_cache"):
            tok.chunk_cache.clear()

    async def exercise():
        with patch.object(model, "container", c):
            for text in prompts:
                modes = [expected(text, special) for special in (False, True)]
                assert modes[0] != modes[1], "This probe needs a Qwen tokenizer with ChatML markers"
                lengths.append([len(text), len(modes[1]), len(modes[0])])
                for mode in (True, False):
                    for foreground in (not mode, mode):
                        for i in range(args.rounds):
                            clear()
                            short = [f"<|im_start|>{i} #{j}<|im_end|>" for j in range(7)]
                            target = [expected(s, foreground) for s in short]
                            task = asyncio.create_task(c.encode_prompt_async(text, False, mode))
                            await asyncio.sleep(0)
                            for s, want in zip(short, target):
                                await asyncio.sleep(0)
                                req = TokenEncodeRequest(text=s, add_bos_token=False, encode_special_tokens=foreground)
                                got = await router.encode_tokens(req)
                                assert got.tokens == want and got.length == len(want)
                                results["short"] += 1
                            ids = (await task)[0].tolist()
                            assert ids == modes[mode], (len(text), mode, foreground, len(ids), len(modes[mode]))
                            results["long"] += 1
                            assert (await c.encode_prompt_async(text, False, mode))[0].tolist() == modes[mode]
                            results["tabby_repeats"] += 1
                            c.encode_cache.clear()
                            assert encode(text, mode) == modes[mode]
                            results["engine_repeats"] += 1
                            if i == 0:
                                assert encode(text + " extra", mode) == expected(text + " extra", mode)
                                results["extended"] += 1

    asyncio.run(exercise())
    clear()
    texts = prompts + ["<|im_start|>", "plain <|im_end|>"]
    reference = {(text, state): expected(text, state) for text in texts for state in (False, True)}

    def stress(worker):
        for i in range(28):
            text = texts[(i + worker) % len(texts)]
            state = bool((worker + i // 3) % 2)
            assert encode(text, state) == reference[text, state]
        return 28

    with ThreadPoolExecutor(max_workers=8) as workers:
        results["eight_threads"] = sum(workers.map(stress, range(8)))
    sha = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    print(json.dumps(dict(tokenizer_sha256_lf=sha, lengths=lengths, passed=results)))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O so all assertions are active")
    main()
