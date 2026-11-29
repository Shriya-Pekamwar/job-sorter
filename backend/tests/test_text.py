from app.classify.text import html_to_text


def test_strips_tags_scripts_and_styles():
    html = (
        "<html><head><style>p{color:red}</style></head>"
        "<body><script>x()</script><p>Hello <b>there</b></p></body></html>"
    )
    assert html_to_text(html) == "Hello there"


def test_block_elements_become_line_breaks():
    assert html_to_text("<p>One</p><p>Two</p>Three<br>Four") == "One\n\nTwo\nThree\nFour"


def test_decodes_entities_and_nbsp():
    assert html_to_text("<p>Fish &amp; Chips&nbsp;&#169;</p>") == "Fish & Chips ©"


def test_collapses_whitespace():
    assert html_to_text("<div>  a \n\n\n   b  </div>") == "a\n\nb"


def test_empty_and_malformed_input():
    assert html_to_text("") == ""
    assert "unclosed" in html_to_text("<div><p>unclosed <b>tag")
