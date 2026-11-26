"""prompt_values: derived placeholders for the progressive prompts."""

from agents.env.llm_policy import prompt_values


def test_windows_scan_and_focus_values():
    v = prompt_values(1876.0, {"window_s": 180, "overlap_s": 30, "scan_every_s": 4, "focus_fps": 3})
    assert v["step_s"] == 150 and v["n_windows"] == 13 and v["windows_example"].startswith("0-180, 150-330")
    assert (v["scan_sheet_s"], v["scan_n"]) == (90.0, 23) and (v["focus_span_s"], v["focus_n"]) == (11.7, 36)
    assert prompt_values(250.0, {"window_s": 300, "overlap_s": 60})["windows_example"] == "0-250"
    assert prompt_values(100.0, {}) == {}
