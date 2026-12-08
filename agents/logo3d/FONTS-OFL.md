# The letter outlines in glyphs.json

`glyphs.json` holds the outlines of A–Z, 0–9 and & from the display face of each type pair in
`build_demo.py`, flattened to polylines by `tools/extract_glyphs.py`. `lib/mark3d.py` sets a business's
initials with them inside the seal at the top of its page.

All six faces are licensed under the **SIL Open Font License, Version 1.1** (https://openfontlicense.org),
and this derived outline data is distributed under the same license:

| key in glyphs.json | face (weight) | copyright |
|---|---|---|
| fraunces | Fraunces (600) | Copyright 2020 The Fraunces Project Authors (github.com/undercasetype/Fraunces) |
| cormorant | Cormorant Garamond (600) | Copyright 2015 The Cormorant Project Authors (github.com/CatharsisFonts/Cormorant) |
| playfair | Playfair Display (600) | Copyright 2017 The Playfair Display Project Authors (github.com/clauseggers/Playfair-Display), with Reserved Font Name "Playfair Display" |
| dmserif | DM Serif Display (400) | Copyright 2014–2017 Adobe Systems Incorporated, with Reserved Font Name 'Source'; Copyright 2019 Google LLC |
| baskerville | Libre Baskerville (700) | Copyright 2012 The Libre Baskerville Project Authors (github.com/impallari/Libre-Baskerville) |
| oswald | Oswald (600) | Copyright 2016 The Oswald Project Authors (github.com/googlefonts/OswaldFont) |

The outline data is not a font and carries none of the Reserved Font Names; it is not sold by itself.
`three.module.min.js` is three.js r170 (MIT, see THREE-LICENSE.txt).
