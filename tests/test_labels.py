from ambiluz import labels


def test_nomes_de_cores_e_brancos():
    assert labels.colour_name(38, 1.0) == "Âmbar"
    assert labels.colour_name(355, 1.0) == "Vermelho"
    assert labels.colour_name(70, 0.5) == "Cor personalizada"
    assert labels.colour_name(200, 0.05) == "Branco (cor)"
    assert labels.white_name(2800) == "Branco quente"


def test_cor_do_branco_interpola():
    assert labels.kelvin_rgb(1000) == labels.WHITES[0][2]
    assert labels.kelvin_rgb(9000) == labels.WHITES[-1][2]
    assert labels.WHITES[0][2][2] < labels.kelvin_rgb(3000)[2] < labels.WHITES[1][2][2]


def test_textos():
    assert labels.plural(1, "lâmpada", "lâmpadas") == "1 lâmpada"
    assert labels.short("a" * 40) == "a" * 27 + "…"
