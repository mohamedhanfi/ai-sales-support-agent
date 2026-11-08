import pytest

from ai.service import GenerateReplyRequest, Message, generate_reply


def test_generate_reply_is_a_phase_3_stub() -> None:
    request = GenerateReplyRequest(
        messages=[Message(sender_type="customer", text="مرحبا")],
        channel="website",
        conversation_id=1,
    )

    with pytest.raises(NotImplementedError, match="Implemented in Phase 3"):
        generate_reply(request)
