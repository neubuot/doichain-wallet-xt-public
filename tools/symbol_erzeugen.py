"""
Erzeugt das Programmsymbol assets/doi-wallet.ico und assets/doi-wallet.png.

Aufruf: python tools/symbol_erzeugen.py   (nur noetig, wenn sich das Symbol aendert)
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

N = 1024
ZIEL = Path(__file__).resolve().parents[1] / "assets"


def main():
    # Groesser drehen und die Mitte nehmen, sonst bleiben leere Ecken
    rand = N // 2
    verlauf = (Image.linear_gradient("L").resize((2 * N, 2 * N)).rotate(35)
               .crop((rand, rand, rand + N, rand + N)))
    grund = Image.composite(Image.new("RGB", (N, N), "#0b5f6b"),
                            Image.new("RGB", (N, N), "#16b3a0"), verlauf)
    maske = Image.new("L", (N, N), 0)
    ImageDraw.Draw(maske).rounded_rectangle((32, 32, N - 32, N - 32), 220, fill=255)
    bild = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    bild.paste(grund, (0, 0), maske)
    ImageDraw.Draw(bild).text((N / 2, N / 2), "iX", fill="white", anchor="mm",
                              font=ImageFont.truetype("segoeuib.ttf", 560))
    ZIEL.mkdir(exist_ok=True)
    klein = bild.resize((256, 256), Image.LANCZOS)
    klein.save(ZIEL / "doi-wallet.png", optimize=True)
    klein.save(ZIEL / "doi-wallet.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])


if __name__ == "__main__":
    main()
