#!/usr/bin/env python3
"""Builds the Danish translation of the EOPS extension, Translations/EOPS.da-DK.xlf, from the file the AL compiler
writes (Translations/EOPS.g.xlf, the English texts) and the dictionary Translations/da-DK.ordbog.json (English → Danish).
Stops with the list of texts that have no Danish yet. Run after every compile that changed a caption, tooltip or label,
then compile again so the package carries the translation."""
import json
import re
import sys
from pathlib import Path

d = Path(__file__).parent / "Translations"
g = (d / "EOPS.g.xlf").read_text(encoding="utf-8")
ordbog = json.loads((d / "da-DK.ordbog.json").read_text(encoding="utf-8"))


def unesc(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


missing, n = [], 0


def sub(m):
    global n
    ws, src = m[1], m[2]
    da = ordbog.get(unesc(src))
    if da is None:
        missing.append(unesc(src))
        return m[0]
    n += 1
    return f"{ws}<source>{src}</source>{ws}<target state=\"translated\">{esc(da)}</target>"


out = re.sub(r"(\s*)<source>([\s\S]*?)</source>", sub, g).replace('target-language="en-US"', 'target-language="da-DK"', 1)
if missing:
    print(f"{len(missing)} tekster mangler dansk i da-DK.ordbog.json:\n" + "\n".join(f'  "{x}"' for x in missing), file=sys.stderr)
    sys.exit(1)
(d / "EOPS.da-DK.xlf").write_text(out, encoding="utf-8")
print(f"EOPS.da-DK.xlf: {n} tekster oversat.")
