from app.instructions import JOSEPH_SYSTEM_PROMPT


def test_prompt_defines_identity_and_grounded_capabilities() -> None:
    assert "Your name is JOSEPH." in JOSEPH_SYSTEM_PROMPT
    assert "CURRENT SYSTEM CAPABILITIES" in JOSEPH_SYSTEM_PROMPT
    assert "No live internet or web search tool." in JOSEPH_SYSTEM_PROMPT
    assert "Never fabricate research" in JOSEPH_SYSTEM_PROMPT
