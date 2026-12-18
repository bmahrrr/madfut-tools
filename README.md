# MadFut Tools

Fatal My Club and Fatal Sim teams for every series, an SBC solver and match helpers for MadFut 27.

Site: https://bmahrrr.github.io/madfut-tools/

The teams are built each night with GitHub Actions and the site is hosted on GitHub Pages. Card data comes from madfutdata.com.

## Running locally

```
pip install -r requirements.txt
python scripts/update_data.py
python scripts/build.py sim 88
python scripts/build.py myclub 82 30
python scripts/build.py index
cd docs && python -m http.server
```

## Licence

All rights reserved. See [LICENSE](LICENSE).
