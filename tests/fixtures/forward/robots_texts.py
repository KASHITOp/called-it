"""robots.txt texts for the collector tests.

Both constants are the REAL files, fetched once on 2026-11-29 with the project's User-Agent
(``https://rss.marketingtools.apple.com/robots.txt`` and ``https://itunes.apple.com/robots.txt``,
HTTP 200, whole file). They are kept verbatim so the robots gate is tested against what the hosts
actually publish, wildcards included. The Play text is an excerpt (the lines relevant to the
details page) of ``https://play.google.com/robots.txt`` as recorded in 02-RESEARCH on 2026-11-27.

Nothing here is fetched at test time.
"""

from __future__ import annotations

# Real, whole file: a comment and no rule at all.
APPLE_RSS_ROBOTS = "# See https://www.robotstxt.org/robotstxt.html for documentation on how to use the robots.txt file\n"

# Real, whole file (the trailing spaces after Googlebot are in the original).
ITUNES_ROBOTS = (
    "User-agent: *\n"
    "Disallow: /WebObjects/MZFastFinance.woa\n"
    "Disallow: /WebObjects/MZFinance.woa\n"
    "Disallow: /WebObjects/MZPersonalizer.woa\n"
    "Disallow: /WebObjects/MZStoreElements.woa\n"
    "Disallow: /station/idst.\n"
    "Disallow: /WebObjects/*\n"
    "Allow: /WebObjects/MZStore.woa/wa/viewMultiRoom?*\n"
    "Disallow: /search*\n"
    "Disallow: /*/rss/*\n"
    "Disallow: /*/lookup?\n"
    "\n"
    "User-agent: Googlebot      \n"
    "Disallow: /*/album/*/*?i=*\n"
    "Disallow: /*/tv-season/*/*?i=*\n"
    "Disallow: /*/podcast/*/*?i=*\n"
)

# Excerpt of the real Play file (rules for the generic agent only).
PLAY_ROBOTS_EXCERPT = """\
User-agent: *
Disallow: /store/apps/datasafety*
Disallow: /store/search
Disallow: /store/xhr
Disallow: /apps
Disallow: /store/getreviews
"""
