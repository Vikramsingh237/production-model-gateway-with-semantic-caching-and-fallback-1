from app.language import detect_language


def test_detects_common_languages_and_uncertain_input():
    assert detect_language("Hola, ¿cómo estás?") == "es"
    assert detect_language("今日は元気ですか") == "ja"
    assert detect_language("12345") == "und"
