"""Edition-locked common procedures in a manual covering multiple engine variants."""
import hashlib


# The 2025 ZMZ edition, p. 2, covers both models. Its service and assembly sections
# distinguish shared procedures from model-specific instructions. Ranges are inclusive PDF text lines.
# Hash each complete page so a different extraction layout cannot inherit the review.
ZMZ_DIGEST = "99cf64334c578d668ce67bc4c9a1d7b0bb1e9c59ddac982b6061ea18533a7147"
SHARED_PROCEDURES = {
    94: ("80e8c982c4374733f646efcb82c6d447d56bdee6974f6c4c1164079bce6d5140",
         [(1, 26, "Техническое обслуживание двигателя")]),
    95: ("1544a4496bf206ea83648abca62e53abe99efdc74d14f87ebed77d95a2ae5eec",
         [(1, 26, "Система смазки")]),
    96: ("f32f5938a8109e0d76ff7ed31796349e1977df8e600eef8139306401d39ac884",
         [(1, 35, "Система смазки")]),
    97: ("9982372babfd56049ca552c18b1742ac77fcc8d20b17def93ea168f5d52e1650",
         [(1, 4, "Система вентиляции картера"), (9, 27, "Система охлаждения")]),
    98: ("3f3fcf49e69f269f4c6dd8adc5cae7322bc5cd1c129737ba5e3d0a4c6f904856",
         [(1, 20, "Система охлаждения")]),
    181: ("f876b4228f71b2b421fe02b3605d03d4be40a89362064ad7cb9b37dafe60547e",
          [(2, 18, "Сборка двигателя. Распределительные валы")]),
    182: ("815f0139a88d6eeb1ce63dbd4b38de0d55d493e2ff549d78957f2ab0efacc50e",
          [(1, 15, "Сборка двигателя. Распределительные валы")]),
}


def shared_procedures(manual, page, digest, lines):
    if manual.id != "zmz-4090-re-rk" or digest != ZMZ_DIGEST or page not in SHARED_PROCEDURES:
        return []
    expected, regions = SHARED_PROCEDURES[page]
    page_text = "\n".join(line for line, _ in lines)
    if hashlib.sha256(page_text.encode()).hexdigest() != expected:
        return []
    return [(title, lines[first - 1:last]) for first, last, title in regions]
