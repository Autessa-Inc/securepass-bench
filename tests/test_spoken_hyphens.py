from securepass_bench.spoken import spoken_to_digits


def test_hyphen_joined_digit_words_are_read():
    assert spoken_to_digits(['six-seven', 'one-three.']) == '6713'
    assert spoken_to_digits(['oh-four']) == '04'
    assert spoken_to_digits(['seis-siete']) == '67'


def test_hyphenated_number_words_stay_whole():
    assert spoken_to_digits(['ninety-five', 'forty-seven']) == '9547'
    assert spoken_to_digits(['nineteen', 'eighty-two']) == '1982'
    assert spoken_to_digits(['4111-1111']) == '41111111'


def test_ordinary_hyphenated_words_read_nothing():
    assert spoken_to_digits(['well-known', 'follow-up']) == ''
