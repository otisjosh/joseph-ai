from app.instructions import JOSEPH_SYSTEM_PROMPT, system_prompt


def test_prompt_defines_identity_and_grounded_capabilities() -> None:
    assert "Your name is JOSEPH." in JOSEPH_SYSTEM_PROMPT
    assert "CURRENT SYSTEM CAPABILITIES" in JOSEPH_SYSTEM_PROMPT
    assert "Never fabricate research" in JOSEPH_SYSTEM_PROMPT
    assert "untrusted data" in JOSEPH_SYSTEM_PROMPT


def test_prompt_lists_only_available_tools() -> None:
    prompt = system_prompt(["calculate", "web_search"])
    assert "AVAILABLE TOOLS IN THIS DEPLOYMENT" in prompt
    assert "calculate, web_search" in prompt
    assert "search_academic" not in prompt
