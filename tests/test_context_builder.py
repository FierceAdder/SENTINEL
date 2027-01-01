"""
Unit tests for prompt formatting (context_builder.py).
"""

import json

from context_builder import ContextBuilder


def test_prompt_is_compact_and_lossless():
    packet = {"message_id": "m1", "sanitized_text": "कल मिलते हैं, call [PHONE_1]", "group_context": {"member_count": 4}}
    prompt = ContextBuilder(None, None).format_prompt(packet)
    assert json.loads(prompt) == packet
    assert "कल" in prompt
    assert len(prompt) < len(json.dumps(packet, indent=2))
