import pytest
from PIL import Image, ImageDraw, ImageFont

from screenproof import compare, pixels
from screenproof.compare import Value, ValuesError, load_values, text_not_translated, text_that_stays_small, values_that_differ
from screenproof.personas import seen_as
from screenproof.report import FONTS
from screenproof.screen import Box

BOX = [10, 10, 200, 40]


def screen(key, *texts, test="Explore", persona=None, density=1, file=""):
    return {"id": key, "test": test, "persona": persona, "density": density, "file": file, "width": 400, "height": 800,
            "texts": [{"text": t, "box": BOX} if isinstance(t, str) else t for t in texts]}


def person(key, text_size=1.0, language=None, notes=()):
    return {"id": key, "text_size": text_size, "language": language, "notes": list(notes)}


CREDIT = Value("Credit", ("Available credit", "Credit you can use"))


def test_a_value_that_differs_between_screens_is_found():
    screens = [screen("s1", "Available credit", "£129.00"), screen("s2", "Credit you can use: £49.00")]
    found, notes = values_that_differ(screens, [CREDIT])
    assert [(f.kind, f.screen["id"]) for f in found] == [("values-differ", "s2")]
    assert "£129.00" in found[0].detail and "£49.00" in found[0].detail
    assert notes == []


@pytest.mark.parametrize("a, b", [("£1,290.00", "£1290"), ("£ 49", "£49.00")])
def test_the_same_value_written_differently_is_not_a_fault(a, b):
    screens = [screen("s1", "Available credit", a), screen("s2", "available credit " + b)]
    assert values_that_differ(screens, [CREDIT])[0] == []


def test_values_are_compared_within_a_test_unless_asked_and_never_between_personas():
    apart = [screen("s1", "Available credit £1", test="A"), screen("s2", "Available credit £2", test="B")]
    assert values_that_differ(apart, [CREDIT])[0] == []
    assert len(values_that_differ(apart, [Value("Credit", ("Available credit",), whole_run=True)])[0]) == 1
    people = [screen("s1", "Available credit £1", persona="a"), screen("s2", "Available credit £2", persona="b")]
    assert values_that_differ(people, [CREDIT])[0] == []


def test_a_value_that_could_not_be_compared_is_mentioned():
    assert "not on any screen" in values_that_differ([screen("s1", "Hello")], [CREDIT])[1][0]
    assert "only one screen" in values_that_differ([screen("s1", "Available credit £1")], [CREDIT])[1][0]


def test_a_number_far_below_the_label_is_not_its_value():
    assert "not on any" in values_that_differ([screen("s1", "Available credit", "a", "b", "c", "£5")], [CREDIT])[1][0]


def test_loading_values(tmp_path):
    file = tmp_path / "v.yaml"
    file.write_text("- name: Credit\n  after: Balance\n- name: Date\n  after: [On, Starts]\n  pattern: '\\d+ May'\n  within: run\n")
    assert load_values(file) == [Value("Credit", ("Balance",)), Value("Date", ("On", "Starts"), r"\d+ May", True)]


@pytest.mark.parametrize("text", [
    "", "name: x", "- x", "- name: A", "- after: B", "- name: A\n  after: []", "- name: A\n  after: [[]]", "- name: A\n  after: B\n  pattern: '('",
    "- name: A\n  after: B\n  within: week", "- name: A\n  after: B\n  extra: 1", "- [",
])
def test_a_wrong_values_file_is_refused(tmp_path, text):
    file = tmp_path / "v.yaml"
    file.write_text(text)
    with pytest.raises(ValuesError):
        load_values(file)
    with pytest.raises(ValuesError):
        load_values(tmp_path / "missing.yaml")


def _picture(folder, name, size, lines):
    image = Image.new("RGB", (900, 1200), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(FONTS / "DejaVuSans.ttf"), size)
    texts = []
    for number, line in enumerate(lines):
        y = 50 + number * 120
        draw.text((40, y), line, font=font, fill="black")
        texts.append({"text": line, "box": [40, y - 5, 860, y + round(size * 1.4)]})
    image.save(folder / name)
    return texts


LINES = ["Order updates", "News and offers", "Weekly round-up"]


@pytest.mark.parametrize("large, density, is_fault", [(30, 1, True), (58, 1, False), (30, 0.5, False), (60, 2, True)])
def test_text_that_ignores_the_text_size_is_found_whatever_the_screen_density(tmp_path, large, density, is_fault):
    screens = [screen("s1", *_picture(tmp_path, "a.png", 30, LINES), persona="alex", file="a.png"),
               screen("s2", *_picture(tmp_path, "b.png", large, LINES), persona="joan", file="b.png", density=density)]
    found = text_that_stays_small(tmp_path, screens, [person("alex"), person("joan", 2.0)])
    assert [f.kind for f in found] == (["fixed-text"] if is_fault else [])


def test_text_size_is_not_compared_for_personas_with_much_the_same_size(tmp_path):
    texts = _picture(tmp_path, "a.png", 30, LINES)
    screens = [screen("s1", *texts, persona="alex", file="a.png"), screen("s2", *texts, persona="sam", file="a.png")]
    assert text_that_stays_small(tmp_path, screens, [person("alex"), person("sam", 1.1)]) == []
    assert text_that_stays_small(tmp_path, screens, []) == []


GERMAN = ["Mein Konto", "Verfügbares Guthaben", "Sechs Tees probieren", "Guthaben gilt zwölf Monate", "Jetzt gleich bezahlen"]


def test_text_left_in_the_first_language_is_found_once():
    screens = [screen("s1", "Contact the shop", "Tea", "£5.00", persona="alex"),
               screen("s2", *GERMAN, "Contact the shop", "Tea", "£5.00", persona="greta"),
               screen("s3", "Contact the shop", persona="greta")]
    found = text_not_translated(screens, [person("alex"), person("greta", language="de")])
    assert [(f.text, f.screen["id"]) for f in found] == [("Contact the shop", "s2")], "single words may be the same in both"


def test_an_app_that_is_not_translated_at_all_is_one_finding():
    words = ["My account here", "Order updates now", "News and offers", "Contact the shop", "Open every day"]
    screens = [screen("s1", *words, persona="alex"), screen("s2", *words, persona="greta")]
    found = text_not_translated(screens, [person("alex"), person("greta", language="de")])
    assert len(found) == 1 and "does not seem to be translated" in found[0].detail


def test_translation_is_not_judged_when_the_language_was_not_set():
    screens = [screen("s1", "Contact the shop", persona="alex"), screen("s2", "Contact the shop", persona="greta")]
    assert text_not_translated(screens, [person("alex"), person("greta", language="de", notes=["not changed"])]) == []


def _button(text_colour, back="#d6d7d7"):
    image = Image.new("RGB", (900, 200), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((20, 20, 880, 180), 10, fill=back)
    draw.text((380, 80), "Settings", font=ImageFont.truetype(str(FONTS / "DejaVuSans.ttf"), 34), fill=text_colour)
    return image


def test_contrast_measures_the_letters_and_not_the_edge_of_a_button():
    whole = Box(0, 0, 900, 200)
    assert pixels.contrast(_button("black"), whole) > 10
    assert pixels.contrast(_button("#b8b8b8"), whole) < compare.LARGER * 2


def test_contrast_is_not_judged_without_a_plain_background():
    noise = Image.effect_noise((300, 100), 90).convert("RGB")
    assert pixels.contrast(noise, Box(0, 0, 300, 100)) is None
    assert pixels.contrast(Image.new("RGB", (300, 100), "white"), Box(0, 0, 300, 100)) is None
    assert pixels.contrast(noise, Box(0, 0, 2, 2)) is None


def test_the_name_of_the_app_need_not_be_translated():
    screens = [screen("s1", "Harbour Tea", persona="alex"), screen("s2", *GERMAN, "Harbour Tea", persona="greta")]
    people = [person("alex"), person("greta", language="de")]
    assert text_not_translated(screens, people, "harbour tea") == []
    assert len(text_not_translated(screens, people)) == 1


def test_a_value_found_for_only_some_personas_is_mentioned():
    screens = [screen("s1", "Available credit £1", persona="alex"), screen("s2", "Available credit £1", persona="alex"),
               screen("s3", "Guthaben £1", persona="greta")]
    assert "not found for: greta" in values_that_differ(screens, [CREDIT])[1][0]


def test_another_language_is_not_said_to_be_free_of_a_fault():
    people = [{"id": "a", "name": "Alex", "language": None}, {"id": "j", "name": "Joan", "language": None},
              {"id": "g", "name": "Greta", "language": "de"}]
    assert seen_as({"seen_by": {"a": {}}}, {"personas": people}) == "Seen as Alex. Not seen as Joan."
    assert seen_as({"seen_by": {"g": {}}}, {"personas": people}) == "Seen as Greta."


@pytest.mark.parametrize("platform, box, grew", [("ios", [0, 0, 140, 40], True), ("ios", [0, 0, 100, 40], False), ("android", [0, 0, 140, 40], False)])
def test_an_iphone_row_that_grew_around_its_icon_is_not_fixed_text(platform, box, grew):
    before, after = {"density": 2}, {"density": 2, "platform": platform}
    assert compare._ios_box_grew(before, [0, 0, 100, 40], after, box) is grew
